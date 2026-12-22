"""nf-test.jar has one copy of each replaced library, at a fixed release."""
import re
import zipfile

MINIMUM = {
    "com.fasterxml.jackson.core/jackson-core": (2, 21, 7),
    "com.fasterxml.jackson.core/jackson-databind": (2, 21, 7),
    "commons-beanutils/commons-beanutils": (1, 11, 0),
}

with zipfile.ZipFile("/opt/workflow-engines/nf-test/nf-test.jar") as jar:
    names = jar.namelist()
    assert len(names) == len(set(names)), "duplicate files in nf-test.jar"
    for library, minimum in MINIMUM.items():
        text = jar.read(f"META-INF/maven/{library}/pom.properties").decode()
        version = re.search(r"^version=(.+)$", text, re.M)[1].strip()
        assert tuple(map(int, version.split("."))) >= minimum, f"{library} {version}"
        print("nf-test.jar:", library, version)
