"""Slip-on Pi 4B case and a separate fit sample for the 50 mm prism.

Run with `uv run prism_case.py` or Python with CadQuery 2.8 installed.
All dimensions are mm. The origin is the active display centre on the glass.
When looking at the screen, the wide black border and the notch face -Y.
The full case includes the lid. The sample is for trying the optical fit first.
"""

# /// script
# dependencies = ["cadquery==2.8.0"]
# ///

from pathlib import Path

import cadquery as cq
from OCP.IFSelect import IFSelect_ReturnStatus


PRISM = 50.0
PRISM_CLEARANCE = 0.20  # Per side, as on the OpenGhost 50 mm lid.
GLASS_WIDTH = 77.27
GLASS_HEIGHT = 63.51
GLASS_CLEARANCE = 0.15  # Per side.
# Waveshare STEP: the active LCD is 70.08 x 52.56, 2.955 from the narrow edge.
DISPLAY_OFFSET = GLASS_HEIGHT / 2 - (2.955 + 52.56 / 2)

CASE_WIDTH = 94.0
CASE_DEPTH = 89.0
CORNER_RADIUS = 4.0
WALL = 2.4
LID_THICKNESS = 2.8
FACE_GAP = 0.4
GUIDE_DEPTH = 1.4
STACK_HEIGHT = 32.5  # Glass to the bottom of the USB sockets.
HEIGHT_ON_FEET = 44.0  # Glass to the desk with the four brass legs fitted.
DESK_GAP = 2.0


def edge_guide(length):
    """Seat on the opaque border and guide the glass along the outside edge."""
    section = [
        (-1.8, FACE_GAP), (1.8, FACE_GAP),
        (1.8, -GUIDE_DEPTH), (0.4, -GUIDE_DEPTH),
        (0, -GUIDE_DEPTH + 0.4), (0, 0), (-1.8, 0),
    ]
    return cq.Workplane("YZ", origin=(-length / 2, 0, 0)).polyline(section).close().extrude(length)


def make_lid(width):
    opening = PRISM + 2 * PRISM_CLEARANCE
    # A through opening preserves all four corners of the 49.275 mm image.
    # The lid locates the prism laterally. It does not carry its weight.
    lid = (
        cq.Workplane("XY", origin=(0, 0, FACE_GAP))
        .rect(width, CASE_DEPTH).extrude(LID_THICKNESS)
        .edges("|Z").fillet(CORNER_RADIUS)
        .faces(">Z").workplane().rect(opening, opening).cutThruAll()
        .faces(">Z").workplane().center(0, -CASE_DEPTH / 2).circle(2).cutThruAll()
        .faces(">Z").edges().chamfer(0.4)
    )

    x = GLASS_WIDTH / 2 + GLASS_CLEARANCE
    y = GLASS_HEIGHT / 2 + GLASS_CLEARANCE
    # Keep the short front guide clear of the folded touch-panel ribbon.
    for length, angle, dx, dy in [
        (46, 0, 0, y),
        (28, 180, 0, -y),
        (42, 90, -x, 0),
        (42, -90, x, 0),
    ]:
        guide = edge_guide(length).rotate((0, 0, 0), (0, 0, 1), angle)
        lid = lid.union(guide.translate((dx, dy - DISPLAY_OFFSET, 0)))
    return lid


def make_case():
    bottom = DESK_GAP - HEIGHT_ON_FEET
    height = FACE_GAP - bottom
    outer = (
        cq.Workplane("XY", origin=(0, 0, bottom))
        .rect(CASE_WIDTH, CASE_DEPTH).extrude(height)
        .edges("|Z").fillet(CORNER_RADIUS)
    )
    cavity = (
        cq.Workplane("XY", origin=(0, 0, bottom))
        .rect(CASE_WIDTH - 2 * WALL, CASE_DEPTH - 2 * WALL).extrude(height)
        .edges("|Z").fillet(CORNER_RADIUS - WALL)
    )
    skirt = outer.cut(cavity)

    # Open each slot to the bottom so the case slides over connected cables.
    # The inverted Pi's board and USB stack measure 16.6 in the Pi 4B STEP.
    port_top = -STACK_HEIGHT + 16.6 + 3.0
    side = (CASE_WIDTH - WALL) / 2
    rear = (CASE_DEPTH - WALL) / 2
    through = WALL + 2
    for x, y, width, depth, top, axis in [
        (side, -7.45, through, 60, port_top, "X"),   # Ethernet and USB
        (-6.1, rear, 62, through, port_top, "Y"),     # USB-C, HDMI and audio
        (-side, -8.29, through, 32, -5.4, "X"),      # DSI ribbon and microSD
    ]:
        cutter = (
            cq.Workplane("XY", origin=(x, y, bottom))
            .box(width, depth, top - bottom, centered=(True, True, False))
            .edges(f"|{axis} and >Z").fillet(2.5)
        )
        skirt = skirt.cut(cutter)
    return make_lid(CASE_WIDTH).union(skirt)


def export(part, name):
    if len(part.solids().vals()) != 1 or not part.val().isValid():
        raise ValueError(f"Expected a single valid solid for {name}")
    step_file = Path(__file__).with_name(name + ".step")
    if part.val().exportStep(str(step_file)) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise OSError(f"Failed to write {step_file}")
    # Print face down so the guides and walls grow upward without support.
    stl_file = step_file.with_suffix(".stl")
    face_down = part.rotate((0, 0, 0), (0, 1, 0), 180).translate((0, 0, FACE_GAP + LID_THICKNESS))
    if not face_down.val().exportStl(str(stl_file), tolerance=0.02, relative=False):
        raise OSError(f"Failed to write {stl_file}")


if __name__ == "__main__":
    export(make_lid(89.0), "prism_lid")
    export(make_case(), "prism_case")
