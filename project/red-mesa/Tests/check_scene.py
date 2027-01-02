"""Structural audit only. Run with Python 3 and PyYAML installed."""
from pathlib import Path
import json
import re
import yaml

project = Path(__file__).resolve().parents[1] / "UnityProject"
assets = project / "Assets"
read = lambda p: p.read_text(encoding="utf-8-sig")

def objects(path):
    code = read(path)
    headers = list(re.finditer(r"^--- !u!(\d+) &(\d+)\s*$", code, re.M))
    data = {}
    for i, match in enumerate(headers):
        key = int(match.group(2))
        assert key not in data
        last = headers[i+1].start() if i+1 < len(headers) else len(code)
        doc = yaml.safe_load(code[match.end():last])
        assert len(doc) == 1
        data[key] = doc
    assert data
    return data

by_guid = {}
for path in assets.rglob("*"):
    if path.suffix == ".meta":
        continue
    meta = yaml.safe_load(read(Path(str(path)+".meta")))
    guid = meta["guid"]
    assert re.fullmatch("[a-f0-9]{32}", guid) and guid not in by_guid
    by_guid[guid] = path
manifest = json.loads(read(project / "Packages/manifest.json"))
assert "com.unity.modules.audio" in manifest["dependencies"]
for path in project.glob("ProjectSettings/*.asset"):
    objects(path)
scene = assets / "RedMesa/Scenes/Outpost.unity"
settings = objects(project / "ProjectSettings/EditorBuildSettings.asset")
build = settings[1]["EditorBuildSettings"]["m_Scenes"][0]
assert build["enabled"] and project / build["path"] == by_guid[build["guid"]] == scene
for path in [scene, assets / "RedMesa/Art/Mesa.mat"]:
    data = objects(path)
    for ref in re.findall(r"\{fileID: [^}]+\}", read(path)):
        d = yaml.safe_load(ref)
        if "guid" in d:
            assert by_guid[d["guid"]].suffix in (".shader", ".mat", ".cs")
        else:
            assert d["fileID"] == 0 or d["fileID"] in data
data = objects(scene)
counts = {}
for i, record in data.items():
    kind = next(iter(record))
    counts[kind] = counts.get(kind, 0) + 1
    if kind == "GameObject":
        for component in record[kind]["m_Component"]:
            target = data[component["component"]["fileID"]]
            assert next(iter(target.values()))["m_GameObject"]["fileID"] == i
    if kind == "Transform":
        for child in record[kind]["m_Children"]:
            assert data[child["fileID"]]["Transform"]["m_Father"]["fileID"] == i
    if kind == "MonoBehaviour":
        behaviour = record[kind]
        expected = "MesaProp.cs" if "model" in behaviour else "MesaController.cs"
        assert by_guid[behaviour["m_Script"]["guid"]].name == expected
    if kind == "MeshRenderer":
        assert by_guid[record[kind]["m_Materials"][0]["guid"]].name == "Mesa.mat"
assert counts["Camera"] == counts["AudioListener"] == counts["AudioSource"] == 1
assert counts["BoxCollider"] == 8 and counts["MeshRenderer"] == 13
assert data[105]["MonoBehaviour"]["playerSpawn"]["fileID"] == 201
assert by_guid[data[105]["MonoBehaviour"]["palette"]["guid"]].name == "Mesa.mat"
assert data[105]["MonoBehaviour"]["settings"]["magazine"] == 24
print("Scene references OK.", len(by_guid), "assets and folders.", counts)
