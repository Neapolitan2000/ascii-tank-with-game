"""Pi 4B + Waveshare 3.5inch DSI LCD (E), 50 mm prism, removable 16° stand.

Run `uv run enclosure.py`, or use Python with CadQuery 2.8. All units are mm.
The active image centre on the glass is (0, 0, 0). Front / GPIO is -Y.
STEP is in the desk pose. Each STL is a separate part in its print pose.
The optional fit_check pair is a full-scale cut through the front left corner.
"""

# /// script
# dependencies = ["cadquery==2.8.0"]
# ///

from math import radians, sqrt, tan
from pathlib import Path

import cadquery as cq


WIDTH, DEPTH, RADIUS = 108.0, 96.0, 6.0
WALL = 3.0
GLASS_TO_FEET = 44.0
FLOOR = -GLASS_TO_FEET
BASE = FLOOR - 4.8
SEAT = 0.8
TOP = SEAT + 3.2
RIM = 1.6
LID_PLAY = 0.20  # Per side.
PRISM = 50.0
PRISM_PLAY = 0.20
ANGLE = 16.0

# Centres from the four threaded bosses in the Waveshare STEP, measured from
# the active area. The Pi is inverted, with USB and Ethernet on the right.
FEET = [(x, y) for x in (-35.1, 22.9) for y in (-31.95, 17.05)]
LOCKS = [(x, y) for x in (-43.0, 43.0) for y in (-40.7, 40.7)]
JOINT = -22.0
STAND_Y = -41.0
STAND_HOLES = [(-18.0, STAND_Y), (18.0, STAND_Y)]
FLANGE = 3.2
NUT_AF = 5.35  # M2.5 nut, 5.0 across flats, 2.0 thick.
RIBBON_Y = -8.29
RIBBON_WIDTH = 30.0


def slab(width, depth, z0, z1, radius, x=0, y=0):
    return (
        cq.Workplane("XY", origin=(x, y, z0))
        .rect(width, depth).extrude(z1 - z0)
        .edges("|Z").fillet(radius)
    )


def outline(inset, z0, z1):
    return slab(WIDTH - 2 * inset, DEPTH - 2 * inset, z0, z1, RADIUS - inset)


def bores(points, diameter, z0, z1):
    return cq.Workplane("XY", origin=(0, 0, z0)).pushPoints(points).circle(diameter / 2).extrude(z1 - z0)


def make_body():
    shell = outline(0, BASE, TOP).cut(outline(WALL, FLOOR, TOP + 1))
    # The full-depth rim takes the downhill load from the prism and lid.
    shell = shell.cut(outline(RIM, SEAT, TOP + 1))

    # M2.5 x 5 through a 2.1 mm land, leaving 2.9 mm inside each brass foot.
    shell = shell.cut(bores(FEET, 3.2, BASE - 1, FLOOR + 1))
    shell = shell.cut(bores(FEET, 6.2, BASE - 1, FLOOR - 2.1))

    # Recessed access from below. The screw heads seat near the top of the
    # towers, so the four lid screws and both stand screws can all be M2.5 x 8.
    for x, y in LOCKS:
        shell = shell.union(slab(10.6, 10.6, FLOOR, JOINT, 2, x, y))
    shell = shell.cut(bores(LOCKS, 6.8, BASE - 1, JOINT - 2.4))
    shell = shell.cut(bores(LOCKS, 3.1, JOINT - 2.5, JOINT + 1))

    # Stand nuts sit flush in the inner floor. The stand has its own fasteners.
    pockets = (
        cq.Workplane("XY", origin=(0, 0, FLOOR - 2.5)).pushPoints(STAND_HOLES)
        .polygon(6, NUT_AF, circumscribed=True).extrude(3)
    )
    shell = shell.cut(pockets).cut(bores(STAND_HOLES, 3.0, BASE - 1, FLOOR))

    vents = (
        cq.Workplane("XY", origin=(0, 0, BASE - 1))
        .pushPoints([(x, y) for x in (-15, 15) for y in range(-19, 13, 6)])
        .slot2D(24, 2.8).extrude(FLOOR - BASE + 2)
    )
    shell = shell.cut(vents)

    # The pre-connected FFC drops in through the open top of the left slot.
    # The lid has a matching return above the cable.
    side = (WIDTH - WALL) / 2
    for x, y, width, low, high in [
        (-side, RIBBON_Y, RIBBON_WIDTH, -34, TOP + 5),
        (side, -6.95, 57.5, -36, -13.0),
    ]:
        cut = (
            cq.Workplane("XY", origin=(x, y, (low + high) / 2))
            .box(WALL + 2, width, high - low).edges("|X").fillet(3)
        )
        shell = shell.cut(cut)

    # One continuous rear opening clears the overmoulds of the USB-C,
    # two micro-HDMI and audio plugs, recessed behind the rear wall.
    rear = (
        cq.Workplane("XY", origin=(-6.8, (DEPTH - WALL) / 2, -20.5))
        .box(60, WALL + 2, 17).edges("|Y").fillet(3)
    )
    return shell.cut(rear)


def make_lid():
    lid = outline(RIM + LID_PLAY, SEAT, TOP)
    tongue = (
        cq.Workplane("XY", origin=(-WIDTH / 2 + 2, RIBBON_Y, -5.4))
        .rect(4, RIBBON_WIDTH - 0.6).extrude(TOP + 5.4)
    )
    opening = PRISM + 2 * PRISM_PLAY
    lid = (
        lid.union(tongue)
        .cut(cq.Workplane("XY").rect(opening, opening).extrude(TOP + 1))
        .faces(">Z").edges().chamfer(0.30)
    )

    # The nut enters from the inside of each post. Its far end is a half hex
    # so it bottoms out on the screw axis and cannot turn during tightening.
    h = NUT_AF / 2
    r = NUT_AF / sqrt(3)
    slot = (
        cq.Workplane("XY", origin=(0, 0, JOINT + 2))
        .polyline([(-h, -5), (h, -5), (h, r / 2), (0, r), (-h, r / 2)])
        .close().extrude(2.4)
    )
    for x, y in LOCKS:
        post = slab(10, 8, JOINT, SEAT, 1.2, x, y)
        entry = slot if y > 0 else slot.rotate((0, 0, 0), (0, 0, 1), 180)
        lid = lid.union(post.cut(entry.translate((x, y, 0))))
    return lid.cut(bores(LOCKS, 3.0, JOINT - 1, JOINT + 7.5))


def make_stand():
    # Cut both feet with the same desk plane through the rear bottom edge.
    bar = slab(78, 10.5, BASE - FLANGE, BASE, 2, 0, STAND_Y)
    slope = tan(radians(ANGLE))
    rise = DEPTH * slope
    for x in (-32, 32):
        bar = bar.union(slab(14, 10.5, BASE - rise - 1, BASE, 2, x, STAND_Y))
    rear = DEPTH / 2
    desk = (
        cq.Workplane("YZ", origin=(-WIDTH / 2, 0, 0))
        .polyline([(-rear, BASE - rise), (rear, BASE),
                   (rear, BASE - rise - 2), (-rear, BASE - rise - 2)])
        .close().extrude(WIDTH)
    )
    return bar.cut(desk).cut(bores(STAND_HOLES, 3.1, BASE - FLANGE - 1, BASE + 1))


def desk_pose(shape):
    return shape.translate((0, -DEPTH / 2, -BASE)).rotate((0, 0, 0), (1, 0, 0), -ANGLE)


def export_print(part, path, upside_down):
    if len(part.solids().vals()) != 1 or not part.val().isValid():
        raise ValueError(f"Expected one valid solid for {path.name}")
    if upside_down:
        part = part.rotate((0, 0, 0), (1, 0, 0), 180)
    box = part.val().BoundingBox()
    printable = part.val().translate((-box.center.x, -box.center.y, -box.zmin))
    if not printable.exportStl(str(path), tolerance=0.02, relative=False):
        raise OSError(f"Could not export {path}")


if __name__ == "__main__":
    folder = Path(__file__).parent
    samples = folder / "fit_check"
    samples.mkdir(exist_ok=True)
    # Keep one lid lock, its full driver channel, the ledge and one brass foot.
    corner = cq.Workplane("XY", origin=(-55, -49, BASE - 1)).box(
        29, 24, TOP - BASE + 2, centered=False
    )
    assembly = cq.Assembly(name="ASCII Tank V2")
    for name, part, colour, upside_down in [
        ("body", make_body(), (0.19, 0.23, 0.28), False),
        ("lid", make_lid(), (0.32, 0.39, 0.45), True),
        ("stand_16deg", make_stand(), (0.23, 0.30, 0.34), True),
    ]:
        assembly.add(desk_pose(part), name=name, color=cq.Color(*colour))
        export_print(part, folder / f"{name}.stl", upside_down)
        if name in ("body", "lid"):
            export_print(part.intersect(corner), samples / f"{name}_corner.stl", upside_down)
    assembly.export(str(folder / "enclosure.step"))
