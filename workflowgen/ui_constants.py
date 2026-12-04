"""Constants shared by the GUI modules."""

HEADINGS = {"id": "ID", "type": "Type", "name": "Name", "next": "Next →", "yes": "Yes →", "no": "No →",
            "align": "Align ↔", "tries": "Tries", "out": "Out of tries →"}
COL_WIDTHS = {"id": 50, "type": 85, "name": 160, "next": 55, "yes": 55, "no": 55, "align": 60, "tries": 45, "out": 90}
# What the connection columns mean on a loop row (shown in the status bar while editing them).
LOOP_HINTS = {
    "name": "Loop: the name is the condition checked after each try, e.g. 'Payment accepted?'.",
    "next": "Loop: Next is not used by loops (Yes = go on, No = retry, Out of tries = exception).",
    "yes": "Loop: Yes = condition met, the next step (blank = the row below in this thread).",
    "no": "Loop: No = condition not met, the step to retry (blank = the row above in this thread).",
    "out": "Loop: Out of tries = the exception path when all tries are used up (needs Tries).",
    "tries": "Loop: maximum number of tries (blank = repeat until the condition is met).",
}
SELECT_COLOR = "#1e88e5"
TABLE_TYPES = [("Workflow table (JSON, keeps diagram adjustments)", "*.json"), ("CSV table", "*.csv")]
OPEN_TYPES = [("Workflow tables", "*.json *.csv"), ("JSON", "*.json"), ("CSV", "*.csv"), ("All files", "*.*")]
EXPORT_NAMES = {"png": "PNG image", "svg": "SVG vector image", "pdf": "PDF document", "eps": "EPS (PostScript)"}
THREAD_TINTS = ("#eef6ff", "#fff4e5", "#f1f8e9", "#fce4ec", "#ede7f6", "#e0f7fa")  # table row tints per thread
MIN_ZOOM, MAX_ZOOM = 0.25, 4.0
SCROLL_MARGIN = 60  # extra scroll space around the drawing, in screen pixels
HANDLE_RADIUS = 6
# Spacing settings in the style dialog: (DiagramStyle attribute, label, min, max).
GAP_FIELDS = (
    ("step_gap", "Between steps (along the flow)", 10, 400),
    ("branch_gap", "Between shapes side by side (branches)", 10, 400),
    ("thread_gap", "Between threads", 20, 600),
    ("loop_gap", "Loop-back arrows, distance from shapes", 10, 200),
)
BEND_HANDLE = 4  # half size of the square segment handles on a selected arrow (screen pixels)
BEND_SNAP = 4  # a segment dragged back within this distance of its automatic place snaps back
SHIFT_MASK, CONTROL_MASK = 0x1, 0x4  # Tk event.state bits
