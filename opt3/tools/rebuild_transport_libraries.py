"""Rebuild the transport-sensitive archive members with the bundled headers."""
import argparse
import io
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.request
import zipfile

RMW_REF = "b5ad1740ecfc611496a6ba2f12c7540b85cbec8f"
XRCE_REF = "83f129a80770a09aac9e823896ecbf6a0eddf0fc"
PREFIX = "librmw_microxrcedds-"
CUSTOM_TRANSPORT = "libmicroxrcedds_client-custom_transport.c.obj"
OUTPUT_STREAM = "libmicroxrcedds_client-output_reliable_stream.c.obj"
SESSION = "libmicroxrcedds_client-session.c.obj"
ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "micro_ros_stm32cubemx_utils/microros_static_library_ide/libmicroros"


def extract_source(directory, repository, ref, source_zip):
    if source_zip:
        data = source_zip.read_bytes()
    else:
        url = f"https://codeload.github.com/{repository}/zip/{ref}"
        with urllib.request.urlopen(url, timeout=30) as response:
            data = response.read()
    with zipfile.ZipFile(io.BytesIO(data)) as upstream:
        upstream.extractall(directory)
    return directory / f"{repository.rsplit('/', 1)[1]}-{ref}"


def keep_heartbeat_deadline(source):
    text = source.read_text()
    # Receiving another frame before the deadline must not move it forward.
    old = """            stream->next_heartbeat_tries = 1;
        }
        else if (current_timestamp >= stream->next_heartbeat_timestamp)
        {
            stream->next_heartbeat_tries++;
            must_confirm = true;
        }

        stream->next_heartbeat_timestamp = current_timestamp + MIN_HEARTBEAT_TIME_INTERVAL;"""
    new = """            stream->next_heartbeat_tries = 1;
            stream->next_heartbeat_timestamp = current_timestamp + MIN_HEARTBEAT_TIME_INTERVAL;
        }
        else if (current_timestamp >= stream->next_heartbeat_timestamp)
        {
            stream->next_heartbeat_tries++;
            stream->next_heartbeat_timestamp = current_timestamp + MIN_HEARTBEAT_TIME_INTERVAL;
            must_confirm = true;
        }"""
    if text.count(old) != 1:
        raise ValueError("Unexpected XRCE reliable heartbeat code in the pinned source")
    source.write_text(text.replace(old, new))


def acknowledge_receive_progress(source):
    text = source.read_text()
    start = text.index("            bool input_buffer_used;")
    end = text.index("            break;", start)
    block = text[start:end]
    # Completed data advances last_handled. The heartbeat handler still
    # answers gaps without sending the same NACK for every partial frame.
    ack = "            write_submessage_acknack(session, stream_id);\n"
    if block.count(ack) != 1:
        raise ValueError("Unexpected XRCE receive acknowledgement code in the pinned source")
    block = ("            uxrSeqNum prior = stream ? stream->last_handled : 0;\n" + block).replace(
        ack,
        "            if (stream && stream->last_handled != prior)\n"
        "            {\n"
        "                write_submessage_acknack(session, stream_id);\n"
        "            }\n",
    )
    source.write_text(text[:start] + block + text[end:])


def rebuild(toolchain, rmw_source_zip, xrce_source_zip):
    gcc = toolchain / "arm-none-eabi-gcc.exe"
    ar = toolchain / "arm-none-eabi-ar.exe"
    archive = LIB / "libmicroros.a"
    rmw_config = (LIB / "include/rmw_microxrcedds_c/config.h").read_text()
    xrce_config = (LIB / "include/uxr/client/config.h").read_text()
    for direction in ("INPUT", "OUTPUT"):
        key = f"RMW_UXRCE_STREAM_HISTORY_{direction}"
        if not re.search(rf"^#define\s+{key}\s+4\b", rmw_config, re.M):
            raise ValueError("The bundled RMW header must specify history 4 in both directions")
    if not re.search(r"^#define\s+UXR_CONFIG_CUSTOM_TRANSPORT_MTU\s+(2048|3136)\b", xrce_config, re.M):
        raise ValueError("The XRCE header must specify the 2048- or 3136-byte custom transport MTU")

    archive_members = subprocess.check_output([ar, "t", archive], text=True).splitlines()
    members = [member for member in archive_members if member.startswith(PREFIX)]
    if not members or len(set(members)) != len(members) or any(
            archive_members.count(member) != 1 for member in (CUSTOM_TRANSPORT, OUTPUT_STREAM, SESSION)):
        raise ValueError("Unexpected member layout in the bundled library")

    flags = [
        "-mcpu=cortex-m33", "-mthumb", "-mfpu=fpv5-sp-d16", "-mfloat-abi=hard",
        "-O2", "-std=gnu11", "--specs=nano.specs", "-ffunction-sections", "-fdata-sections",
        "-DHAVE_C_TYPESUPPORT",
    ]
    with tempfile.TemporaryDirectory() as directory:
        build = Path(directory)
        rmw = extract_source(build, "micro-ROS/rmw_microxrcedds", RMW_REF, rmw_source_zip)
        xrce = extract_source(build, "eProsima/Micro-XRCE-DDS-Client", XRCE_REF, xrce_source_zip)
        sources = rmw / "rmw_microxrcedds_c/src"
        by_name = {path.name: path for path in sources.rglob("*.c")}
        objects = []
        for member in members:
            source = by_name[member.removeprefix(PREFIX).removesuffix(".obj")]
            obj = build / member
            subprocess.run([gcc, *flags, "-I", LIB / "include", "-I", sources,
                            "-c", source, "-o", obj], check=True)
            objects.append(obj)
        client_sources = xrce / "src/c"
        custom_transport = client_sources / "profile/transport/custom/custom_transport.c"
        output_stream = client_sources / "core/session/stream/output_reliable_stream.c"
        session = client_sources / "core/session/session.c"
        keep_heartbeat_deadline(output_stream)
        acknowledge_receive_progress(session)
        client_members = ((CUSTOM_TRANSPORT, custom_transport), (OUTPUT_STREAM, output_stream), (SESSION, session))
        for member, source in client_members:
            obj = build / member
            subprocess.run([gcc, *flags, "-I", LIB / "include", "-I", client_sources,
                            "-c", source, "-o", obj], check=True)
            objects.append(obj)
        replacement = build / archive.name
        replacement.write_bytes(archive.read_bytes())
        subprocess.run([ar, "rcs", replacement, *objects], check=True)
        archive.write_bytes(replacement.read_bytes())
    print(f"Rebuilt {len(members)} RMW members at {RMW_REF} and {len(client_members)} XRCE members at {XRCE_REF}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--toolchain", type=Path, required=True, help="CubeIDE ARM GNU bin directory")
    parser.add_argument("--rmw-source-zip", type=Path, help="Optional pinned RMW source ZIP")
    parser.add_argument("--xrce-source-zip", type=Path, help="Optional pinned XRCE client source ZIP")
    args = parser.parse_args()
    rebuild(args.toolchain, args.rmw_source_zip, args.xrce_source_zip)
