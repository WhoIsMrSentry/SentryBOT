"""SentryBOT.step -> robot_raw.glb (what is seen), inside_raw.glb (boards, motors, sensors) and rig.json.

    python step_to_glb.py SentryBOT.step out/

Reading the STEP takes minutes and is done once: the result is kept beside the output as robot.xbf. `pack.mjs` then
makes the two files small enough for the console. Which part turns with what is decided here, by the names and places
of the parts in the STEP: a new STEP with other names needs `piece_of`, `is_inside` and `WHEELS` looked at.
"""
from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

import numpy as np
import trimesh
from OCP.BinXCAFDrivers import BinXCAFDrivers
from OCP.Bnd import Bnd_Box
from OCP.BRep import BRep_Tool
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.collections import Sequence_TDF_Label
from OCP.GProp import GProp_GProps
from OCP.Quantity import Quantity_Color
from OCP.ShapeCustom import ShapeCustom
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TCollection import TCollection_AsciiString, TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDF import TDF_Label, TDF_Tool
from OCP.TDocStd import TDocStd_Application, TDocStd_Document
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS
from OCP.XCAFDoc import XCAFDoc_ColorTool, XCAFDoc_ColorType, XCAFDoc_DocumentTool, XCAFDoc_ShapeTool
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

FORMAT = TCollection_ExtendedString("BinXCAF")
as_face = getattr(TopoDS, "Face_s", None) or TopoDS.Face

# part name starts with: (largest gap in mm, largest angle in rad, smallest part that is kept in mm)
FINENESS = {
    "SentryBOT_Sandvic": (0.8, 1.3, 3.4), "SoundBoard": (0.8, 1.3, 3.4), "Laser": (0.15, 1.0, 1), "Ultrasonic": (0.2, 1.1, 1),
    "=>[0:1:1:32]": (0.25, 0.75, 1), "40x40": (0.3, 0.9, 1), "PCB - Modulo": (0.3, 0.9, 2), "SG90": (0.3, 1.1, 2),
    "Pantalla": (0.4, 1.1, 2.4), "Neopixel": (0.2, 0.8, 1.5), "WS2812": (0.2, 0.8, 1), "raspicam": (0.15, 0.6, 1),
    "HX1838": (0.2, 0.8, 1), "Lcd": (0.3, 0.8, 2), "gearbox": (0.3, 0.8, 2), "Nima": (0.4, 1.1, 3), "10": (0.25, 0.75, 1),
    "=>[0:1:1:31]": (0.25, 0.7, 1), "Single": (0.25, 0.7, 1), "Head Assembly": (0.08, 0.35, 1), "Head:1": (0.12, 0.4, 1),
}
USUAL_FINENESS = (0.15, 0.4, 1)
TOO_FINE = ("_via", "_pad", "_silkscreen", "_copper")  # layers of the circuit boards that nobody can see

# The tracks: centre of every wheel that turns (x forward, y left, z up; mm).
WHEELS = {
    "sprFR": (340, -160, -473), "sprFL": (340, 210, -473), "sprRR": (520, -160, -473), "sprRL": (520, 210, -473),
    "drvR": (430, -158, -394), "drvL": (430, 208, -394),
}
MIDDLE_Y = 25  # between the left and the right half
FLOOR_OF_HEAD_Z = 10
GROUND_LINK_X = 430

BOARDS = ("SentryBOT_Sandvic", "SoundBoard")
INNER_PARTS = BOARDS + ("SG90", "PCB - Modulo", "Neopixel", "WS2812")
# Not part of the housing but in sight from outside: always there, and whole when the housing turns to glass.
SEEN_PARTS = ("MG996R", "Nima", "gearbox", "HX1838", "Pantalla")
# White in the STEP: the glass of the eyes, whose picture is drawn by the page, and the metal ends of the motors.
WHITE_IS_REALLY = {"Pantalla": (0.004, 0.006, 0.012), "Nima": (0.2, 0.21, 0.23)}
LASER_INSIDES = ("LD module tension", "Mitsubishi", "LD module diode")
HEAD_PARTS = {
    "part_object_id_9": "neck", "part_object_id_15": "neck", "part_object_id_4": "horn", "part_object_id_14": "horn",
    "part_object_id_16": "rod",
}
FACE_PLATE = "=>[0:1:1:207]"
BROW_BLUE, JEWEL_GREY = (0.15, 0.55, 0.7), (0.35, 0.35, 0.35)

# The STEP holds only the horn of the pan servo. Its body is the same MG996R as the tilt servo's, so that one is copied
# into the empty 40x20 mm pocket of the neck.
TILT_SHAFT_END = np.array([427.4, 50.3, -55.1])
PAN_SHAFT_END = np.array([412.1, 24.8, 5.25])  # 3 mm inside the horn, as the tilt servo's


# --- reading -------------------------------------------------------------------------------------------------------


def open_model(step: Path, kept: Path) -> TDocStd_Document:
    app = TDocStd_Application()
    BinXCAFDrivers.DefineFormat_s(app)
    model = TDocStd_Document(FORMAT)
    if kept.exists():
        app.Open(TCollection_ExtendedString(str(kept)), model)
        return app.GetDocument(app.NbDocuments(), model)[0]
    app.NewDocument(FORMAT, model)
    reader = STEPCAFControl_Reader()
    reader.SetColorMode(True)
    reader.SetNameMode(True)
    reader.SetLayerMode(False)
    reader.ReadFile(str(step))
    if not reader.Transfer(model):
        raise SystemExit(f"{step} could not be read")
    app.SaveAs(model, TCollection_ExtendedString(str(kept)))
    return model


def entry_of(label) -> str:
    text = TCollection_AsciiString()
    TDF_Tool.Entry_s(label, text)
    return text.ToCString()


def name_of(label) -> str:
    name = TDataStd_Name()
    return name.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(), name) else ""


def color_of(label):
    color = Quantity_Color()
    for kind in (XCAFDoc_ColorType.XCAFDoc_ColorSurf, XCAFDoc_ColorType.XCAFDoc_ColorGen):
        if XCAFDoc_ColorTool.GetColor_s(label, kind, color):
            return tuple(round(value, 3) for value in (color.Red(), color.Green(), color.Blue()))
    return None


def each(sequence):
    return (sequence.Value(i) for i in range(1, sequence.Length() + 1))


def faces_of(shape):
    found = TopExp_Explorer(shape, TopAbs_FACE)
    while found.More():
        yield found.Current()
        found.Next()


def size_of(shape) -> float:
    box = Bnd_Box()
    BRepBndLib.Add_s(shape, box, False)
    if box.IsVoid():
        return 0.0
    low, high = box.CornerMin(), box.CornerMax()
    return float(np.linalg.norm([high.X() - low.X(), high.Y() - low.Y(), high.Z() - low.Z()]))


def parts_of(model):
    """Every single part as (names from the outside in, label of its shape, place, colour; the outer colour wins)."""

    def walk(label, place, names, color):
        shape = label
        if XCAFDoc_ShapeTool.IsReference_s(label):
            place = place.Multiplied(XCAFDoc_ShapeTool.GetLocation_s(label))
            shape = TDF_Label()
            XCAFDoc_ShapeTool.GetReferredShape_s(label, shape)
        color, own = color or color_of(label), name_of(label)
        names = names + [own if own and not own.startswith("NAUO") else name_of(shape)]
        if not XCAFDoc_ShapeTool.IsAssembly_s(shape):
            yield names, shape, place, color or color_of(shape)
            return
        children = Sequence_TDF_Label()
        XCAFDoc_ShapeTool.GetComponents_s(shape, children)
        for child in each(children):
            yield from walk(child, place, names, color or color_of(shape))

    roots = Sequence_TDF_Label()
    XCAFDoc_DocumentTool.ShapeTool_s(model.Main()).GetFreeShapes(roots)
    for root in each(roots):
        yield from walk(root, TopLoc_Location(), [], None)


# --- triangles -----------------------------------------------------------------------------------------------------


def matrix_of(place) -> np.ndarray:
    move = place.Transformation()
    return np.array([[move.Value(i, j) for j in range(1, 5)] for i in range(1, 4)] + [[0, 0, 0, 1]])


def _face_mesh(face):
    """Corners, normals and triangles of one face, or None."""
    place = TopLoc_Location()
    mesh = BRep_Tool.Triangulation_s(face, place)
    if mesh is None:
        return None
    move = matrix_of(place)
    corners = np.array([[p.X(), p.Y(), p.Z()] for p in (mesh.Node(i) for i in range(1, mesh.NbNodes() + 1))])
    corners = corners @ move[:3, :3].T + move[:3, 3]
    triangles = np.array([mesh.Triangle(i).Get() for i in range(1, mesh.NbTriangles() + 1)], int) - 1
    if face.Orientation() == TopAbs_REVERSED:
        triangles = triangles[:, ::-1]
    first, second, third = (corners[triangles[:, i]] for i in range(3))
    areas = np.cross(second - first, third - first)
    real = np.linalg.norm(areas, axis=1) > 1e-7
    triangles, areas = triangles[real], areas[real]
    normals = np.zeros_like(corners)
    for i in range(3):
        np.add.at(normals, triangles[:, i], areas)
    normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-12)
    return corners, normals, triangles


def joined(meshes):
    corners, normals, triangles, count = [], [], [], 0
    for v, n, t in meshes:
        corners.append(v)
        normals.append(n)
        triangles.append(t + count)
        count += len(v)
    return np.vstack(corners), np.vstack(normals), np.vstack(triangles)


def is_torn(face, mesh) -> bool:
    """True when a good part of the face has no triangles."""
    real, found = GProp_GProps(), 0.0
    BRepGProp.SurfaceProperties_s(face, real)
    if mesh is not None:
        first, second, third = (mesh[0][mesh[2][:, i]] for i in range(3))
        found = np.linalg.norm(np.cross(second - first, third - first), axis=1).sum() / 2
    return abs(abs(real.Mass()) - found) > max(4.0, abs(real.Mass()) * 0.15)


def face_meshes(shape, gap: float, angle: float):
    """The mesh of every face, in the order of the faces.

    The mesher loses some cones, among them the discs of the wheels. As surfaces of revolution they come out whole.
    """
    for way in (shape, None):
        way = way or ShapeCustom.ConvertToRevolution_s(shape)
        BRepMesh_IncrementalMesh(way, gap, False, angle, True)
        faces = [as_face(face) for face in faces_of(way)]
        meshes = [_face_mesh(face) for face in faces]
        if not any(map(is_torn, faces, meshes)):
            break
    return meshes


def meshes_of(label, gap: float, angle: float):
    """The part as [(own colour or None, corners, normals, triangles)], in its own place."""
    shape = XCAFDoc_ShapeTool.GetShape_s(label)
    painted, painted_shapes = {}, Sequence_TDF_Label()
    XCAFDoc_ShapeTool.GetSubShapes_s(label, painted_shapes)
    for sub in each(painted_shapes):
        color = color_of(sub)
        if color:
            painted.update((hash(face), color) for face in faces_of(XCAFDoc_ShapeTool.GetShape_s(sub)))
    by_color = {}
    for face, mesh in zip(faces_of(shape), face_meshes(shape, gap, angle), strict=True):
        if mesh is not None:
            by_color.setdefault(painted.get(hash(face)), []).append(mesh)
    return [(color, *joined(found)) for color, found in by_color.items()]


def bodies_of(corners, triangles):
    """The pieces of a mesh that do not touch each other, as (corner numbers, triangles)."""
    points, same = np.unique(np.round(corners, 2), axis=0, return_inverse=True)
    t = same.reshape(-1)[triangles]
    edges = np.r_[t[:, 0], t[:, 1]], np.r_[t[:, 1], t[:, 2]]
    graph = coo_matrix((np.ones(len(t) * 2), edges), shape=(len(points),) * 2)
    body = connected_components(graph, directed=False)[1][t[:, 0]]
    for number in np.unique(body):
        used, own = np.unique(triangles[body == number], return_inverse=True)
        yield used, own.reshape(-1, 3)


# --- what moves with what --------------------------------------------------------------------------------------------


def near(a, b, gap) -> bool:
    return all(abs(x - y) < gap for x, y in zip(a, b))


def is_inside(part: str, leaf: str) -> bool:
    if part.startswith("Lcd"):
        return not leaf.startswith("20x4")
    return part.startswith(INNER_PARTS)


def is_seen(part: str, leaf: str) -> bool:
    return part.startswith(SEEN_PARTS) or (part.startswith("Laser") and leaf.startswith(LASER_INSIDES))


def piece_of(part: str, leaf: str, color, low, high) -> str:
    """The moving piece that a body belongs to; the page turns these, see `scene.js`."""
    middle, size = (low + high) / 2, high - low
    left = middle[1] > MIDDLE_Y
    place = "head" if middle[2] > FLOOR_OF_HEAD_Z else "base"
    if is_inside(part, leaf):
        return f"in_{place}"
    if is_seen(part, leaf):
        return f"seen_{place}"
    if part.startswith("Head Assembly"):
        return "earL" if left else "earR"
    if part == "Head:1":
        return HEAD_PARTS.get(leaf.split(":")[0], "head")
    if part.startswith(("=>[0:1:1:31]", "Single")):
        return "link"
    if part.startswith(("10", "=>[0:1:1:32]", "Roller")):
        turns = max(size[0], size[2]) < 72 and size[1] < 34
        return next((name for name, at in WHEELS.items() if turns and near(middle, at, 8)), "base")
    if part.startswith(FACE_PLATE) and color:
        if near(color, BROW_BLUE, 0.06):
            return "browR" if left else "browL"
        if near(color, JEWEL_GREY, 0.06):
            return "jewel"
    return "head" if part.startswith((FACE_PLATE, "raspicam")) else "base"


def as_pan_servo(corners, normals):
    """The tilt servo's body, turned and moved to where the pan servo sits."""
    along, up = np.array([1.0, 0, -1.0]) / 2**0.5, np.array([0, 1.0, 0])
    was = np.stack([along, np.cross(up, along), up], 1)
    back, top = np.array([-1.0, 0, 0]), np.array([0, 0, 1.0])
    turn = np.stack([back, np.cross(top, back), top], 1) @ was.T
    return (corners - TILT_SHAFT_END) @ turn.T + PAN_SHAFT_END, normals @ turn.T


class Pieces:
    """All bodies of the robot, sorted by the piece they move with and by colour."""

    def __init__(self) -> None:
        self.found = collections.OrderedDict()
        self.links = []

    def add(self, piece, color, mesh) -> None:
        self.found.setdefault(piece, collections.OrderedDict()).setdefault(color, []).append(mesh)

    def read(self, model) -> None:
        meshes, servo = {}, []
        for names, label, place, color in parts_of(model):
            part, leaf = names[2], names[-1]
            gap, angle, smallest = next((v for k, v in FINENESS.items() if part.startswith(k)), USUAL_FINENESS)
            if leaf.split(":")[0].endswith(TOO_FINE) or size_of(XCAFDoc_ShapeTool.GetShape_s(label)) < smallest:
                continue
            if entry_of(label) not in meshes:
                meshes[entry_of(label)] = meshes_of(label, gap, angle)
            for own, corners, normals, triangles in meshes[entry_of(label)]:
                servo += self._sort(part, leaf, own or color or (0.8, 0.8, 0.8), matrix_of(place), corners, normals, triangles)
        for color, (corners, normals, triangles) in servo:
            self.add("seen_neck", color, (*as_pan_servo(corners, normals), triangles))

    def _sort(self, part, leaf, color, move, corners, normals, triangles):
        corners, normals = corners @ move[:3, :3].T + move[:3, 3], normals @ move[:3, :3].T
        if np.linalg.det(move[:3, :3]) < 0:
            triangles = triangles[:, ::-1]
        if min(color) > 0.95:
            color = next((real for name, real in WHITE_IS_REALLY.items() if part.startswith(name)), color)
        servo = []
        for used, own in bodies_of(corners, triangles):
            mesh = corners[used], normals[used], own
            low, high = mesh[0].min(0), mesh[0].max(0)
            if part.startswith(BOARDS) and np.linalg.norm(high - low) < 2.6:
                continue
            piece = piece_of(part, leaf, color, low, high)
            if piece == "link":
                self.links.append((color, mesh))
                continue
            self.add(piece, color, mesh)
            if part.startswith("MG996R"):
                servo.append((color, mesh))
        return servo

    def track(self):
        """Keeps one link, in its own place, and returns the path of each side; the page lays the links along it."""
        centers = np.array([(mesh[0].min(0) + mesh[0].max(0)) / 2 for _, mesh in self.links])
        paths = []
        for side in (centers[:, 1] < MIDDLE_Y, centers[:, 1] > MIDDLE_Y):
            around = centers[side] - centers[side].mean(0)
            paths.append(centers[side][np.argsort(np.arctan2(around[:, 2], around[:, 0]))].round(2).tolist())
        on_ground = np.abs(centers[:, 2] - centers[:, 2].min()) * 10 + np.abs(centers[:, 0] - GROUND_LINK_X)
        flat = int(np.argmin(on_ground))
        color, (corners, normals, triangles) = self.links[flat]
        self.add("link", color, (corners - centers[flat], normals, triangles))
        return paths


# --- writing ---------------------------------------------------------------------------------------------------------


def material_of(color):
    light = max(color)
    metal = max(color) - min(color) < 0.06 and 0.3 < light < 0.86
    return trimesh.visual.material.PBRMaterial(
        baseColorFactor=[int(round(255 * value)) for value in np.maximum(color, 0.018)] + [255],
        metallicFactor=0.75 if metal else 0, roughnessFactor=0.35 if metal else 0.52 if light > 0.1 else 0.6)


def save(pieces, path: Path) -> None:
    scene, count = trimesh.Scene(), 0
    for name, by_color in pieces:
        alike = collections.OrderedDict()  # colours that nobody can tell apart become one
        for color, meshes in by_color.items():
            alike.setdefault(tuple(round(value * 25) for value in color), (color, []))[1].extend(meshes)
        for number, (color, meshes) in enumerate(alike.values()):
            corners, normals, triangles = joined(meshes)
            mesh = trimesh.Trimesh(corners, triangles, vertex_normals=normals, process=False)
            mesh.visual = trimesh.visual.TextureVisuals(material=material_of(color))
            scene.add_geometry(mesh, node_name=f"{name}__{number}", geom_name=f"{name}__{number}")
            count += len(triangles)
    path.write_bytes(scene.export(file_type="glb", include_normals=True))
    print(f"{path.name}: {count} triangles")


def main(step: Path, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    pieces = Pieces()
    pieces.read(open_model(step, out / "robot.xbf"))
    paths = pieces.track()
    save([item for item in pieces.found.items() if not item[0].startswith("in_")], out / "robot_raw.glb")
    save([item for item in pieces.found.items() if item[0].startswith("in_")], out / "inside_raw.glb")
    (out / "rig.json").write_text(json.dumps({"path": paths, "wheels": WHEELS}), encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    main(Path(sys.argv[1]), Path(sys.argv[2]))
