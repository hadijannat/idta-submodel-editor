"""Use the 1.0.3 file checks without importing its unrelated API tests."""

import json
import sys


def main(format_name: str, path: str) -> int:
    from aas_test_engines import file

    check = {
        "aasx": file.check_aasx_file,
        "json": file.check_json_file,
        "xml": file.check_xml_file,
    }[format_name]
    with open(path, "rb") as artifact:
        result = check(artifact)
    print(json.dumps(result.to_dict()))
    return 0 if result.ok() else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
