from io import BytesIO
from pathlib import Path, PurePosixPath
import zipfile

from openpyxl import load_workbook


MAX_ZIP_ENTRIES = 2000
MAX_MEMBER_UNCOMPRESSED_SIZE = 100 * 1024 * 1024
MAX_TOTAL_UNCOMPRESSED_SIZE = 200 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100
COMPRESSION_RATIO_THRESHOLD_BYTES = 10 * 1024 * 1024
MAX_XML_SCAN_SIZE = 20 * 1024 * 1024


def _contains_forbidden_xml_dtd(raw_bytes):
    if not raw_bytes:
        return False

    candidates = []
    if raw_bytes.startswith(b"\xff\xfe"):
        candidates.append(raw_bytes.decode("utf-16-le", errors="ignore"))
    elif raw_bytes.startswith(b"\xfe\xff"):
        candidates.append(raw_bytes.decode("utf-16-be", errors="ignore"))
    elif b"\x00" in raw_bytes[:200]:
        candidates.append(raw_bytes.decode("utf-16-le", errors="ignore"))
        candidates.append(raw_bytes.decode("utf-16-be", errors="ignore"))
        candidates.append(raw_bytes.decode("utf-8", errors="ignore"))
    else:
        candidates.append(raw_bytes.decode("utf-8", errors="ignore"))

    for text in candidates:
        lowered = text.lower()
        if "<!doctype" in lowered or "<!entity" in lowered:
            return True
    return False


def _is_unsafe_zip_member_name(name):
    if not name or "\\" in name or "\x00" in name:
        return True
    pure = PurePosixPath(name)
    if (
        not pure.parts
        or pure.is_absolute()
        or ".." in pure.parts
        or ":" in pure.parts[0]
    ):
        return True
    return False


def validate_ooxml_archive(source, *, allow_macros=False):
    """
    Validate an uploaded/stored OOXML workbook (.xlsx/.xlsm/.docx/.pptx)
    before openpyxl or other XML parsers open it.

    Guards against:
    - Non-ZIP / spoofed files
    - Zip bombs (entry count, uncompressed byte caps, extreme compression ratio)
    - Zip Slip / unsafe member paths
    - XXE & XML Billion Laughs (rejects <!DOCTYPE / <!ENTITY in all XML/RELS parts)
    - Disguised VBA macros inside non-macro formats (e.g., vbaProject.bin in .xlsx)
    """
    saved_position = None
    if isinstance(source, (bytes, bytearray)):
        archive_source = BytesIO(source)
    elif isinstance(source, (str, Path)):
        archive_source = Path(source)
    else:
        saved_position = source.tell()
        source.seek(0)
        archive_source = source

    try:
        try:
            archive = zipfile.ZipFile(archive_source, "r")
        except (zipfile.BadZipFile, OSError, ValueError) as error:
            raise ValueError(
                "The uploaded file is not a valid Office Open XML archive."
            ) from error

        with archive:
            infos = archive.infolist()
            if not infos:
                raise ValueError("The uploaded archive is empty.")
            if len(infos) > MAX_ZIP_ENTRIES:
                raise ValueError(
                    "The uploaded archive contains too many entries."
                )

            total_uncompressed = 0
            has_content_types = False

            for info in infos:
                name = info.filename
                if _is_unsafe_zip_member_name(name):
                    raise ValueError(
                        "The uploaded archive contains an unsafe entry path."
                    )

                normalized_name = name.lstrip("/").lower()
                if normalized_name == "[content_types].xml":
                    has_content_types = True

                if (
                    not allow_macros
                    and normalized_name.endswith("vbaproject.bin")
                ):
                    raise ValueError(
                        "Macro-enabled content is not allowed in .xlsx files."
                    )

                if info.file_size < 0 or info.compress_size < 0:
                    raise ValueError("Invalid archive entry size.")
                if info.file_size > MAX_MEMBER_UNCOMPRESSED_SIZE:
                    raise ValueError(
                        "An archive entry exceeds the maximum permitted size."
                    )

                total_uncompressed += info.file_size
                if total_uncompressed > MAX_TOTAL_UNCOMPRESSED_SIZE:
                    raise ValueError(
                        "The uncompressed archive exceeds the maximum permitted size."
                    )

                if info.file_size > COMPRESSION_RATIO_THRESHOLD_BYTES:
                    if (
                        info.compress_size == 0
                        or (info.file_size / info.compress_size)
                        > MAX_COMPRESSION_RATIO
                    ):
                        raise ValueError(
                            "The archive failed decompression safety checks."
                        )

                if normalized_name.endswith((".xml", ".rels")):
                    if info.file_size > MAX_XML_SCAN_SIZE:
                        raise ValueError(
                            "An XML entry in the archive exceeds the maximum permitted size."
                        )
                    try:
                        with archive.open(info, "r") as member:
                            xml_bytes = member.read(MAX_XML_SCAN_SIZE + 1)
                    except (zipfile.BadZipFile, RuntimeError, OSError) as error:
                        raise ValueError(
                            "The uploaded archive contains corrupted XML content."
                        ) from error
                    if len(xml_bytes) > MAX_XML_SCAN_SIZE:
                        raise ValueError(
                            "An XML entry in the archive exceeds the maximum permitted size."
                        )
                    if _contains_forbidden_xml_dtd(xml_bytes):
                        raise ValueError(
                            "XML external entities and DTD declarations are not permitted."
                        )

            if not has_content_types:
                raise ValueError(
                    "The uploaded file is not a valid Excel workbook."
                )
    finally:
        if saved_position is not None:
            source.seek(saved_position)


def safe_load_workbook(source, *, allow_macros=None, **kwargs):
    if allow_macros is None:
        if isinstance(source, (str, Path)):
            allow_macros = Path(source).suffix.lower() == ".xlsm"
        else:
            allow_macros = bool(kwargs.get("keep_vba", False))

    validate_ooxml_archive(source, allow_macros=bool(allow_macros))

    if hasattr(source, "seek"):
        source.seek(0)

    kwargs.setdefault("keep_links", False)
    return load_workbook(source, **kwargs)
