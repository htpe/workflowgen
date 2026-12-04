# WorkflowGen

Desktop tool (Python + Tkinter) for building a workflow from a table of steps,
editing the generated diagram by hand, and exporting it as **PNG, SVG, PDF or EPS**.

## Run

```
pip install -r requirements.txt     # Pillow
python -m workflowgen
```

(or `pip install -e .` and run `workflowgen`)

## The step table

| Column | Meaning |
|--------|---------|
| ID     | Unique step identifier, used by the target columns |
| Type   | `start`, `end`, `sequential`, `condition`, `loop` |
| Name   | Text shown in the shape (for a loop: the condition checked after each try) |
| Next → | Target(s) for start/sequential steps. Blank = the next row of the same thread |
| Yes →  | "Yes" target(s) of a condition or loop. Blank = the next row of the same thread |
| No →   | "No" target(s) of a condition. For a loop: the step to retry (blank = the row *above* in the same thread) |
| Align ↔ | Optional: ID of a step (usually in another thread) to put on the same row of the diagram |
| Tries  | Loops only: the maximum number of tries. Blank = repeat until the condition is met |
| Out of tries → | Loops only: where to go when all tries are used up (the exception path) |

**Line breaks:** type `\n` in a name to start a new line in the shape, e.g. `Send invoice\nto customer`. Shapes
grow taller to fit the text unless you set their height yourself. Long lines are still wrapped automatically.

**Align:** both steps end up on the same row. Whichever one is higher moves down, together with everything after
it. If one of the two steps comes after the other in the flow, they can't share a row: the Checks list says so and
the alignment is ignored. See `examples/threads_align.csv`.

Several targets are comma-separated. `-` means "no connection": use it when a blank would link to the next row
but you don't want that. End steps have no outgoing arrows. Shapes: start/end = oval, sequential = rectangle,
condition = diamond, loop = hexagon.

### Loops (retries)

A `loop` step checks a condition after the steps before it and retries them if needed:

- **Yes →**: the condition is met, carry on (blank = the next row of the thread).
- **No →**: not met yet, the step to go back to and try again (blank = the row above in the thread).
- **Tries**: the maximum number of tries. The shape shows "(max 3 tries)".
- **Out of tries →**: where to go when every try failed, e.g. an error-handling step.

Arrows are labelled Yes, No and Out of tries. Loops don't use Next. See `examples/retry_loop.csv`:

```text
S2  sequential  Charge card
S3  loop        Payment accepted?   Tries 3   Out of tries → S7
S4  sequential  Pack order
```

### Threads

The ID prefix before the number is the step's **thread**:

- `S1, S2, S3…` is one thread, `c1, c2…` is another, and `d1…` another.
- IDs without a number (e.g. `PACK`) belong to the thread of the row above.
- A blank Next/Yes only links to the next row *of the same thread*, so threads can sit anywhere in the table without
  running into each other.
- Conditions (or any step) can point into another thread, e.g. `No → c1`, and a thread can jump back, e.g.
  `c2 Yes → S2`.
- In the diagram the main thread (the one with the start step) is the left column. Every other thread gets its own
  column to the right, starting below the step that leads into it.
- Rows of other threads are tinted in the table. The Checks list warns when the last step of a thread has no Next.
- Right-click a step → **Branch into new thread** to start one (c, d, e… are picked automatically). Right-click empty
  space → **Start new thread here** does the same without connecting it. Add / Insert in the table create IDs in the
  thread of the neighbouring row (e.g. `c3`).

See `examples/threads.csv`.

## Using the app

**Table**
- Add / Insert above / Delete / ▲▼, or right-click the table. Double-click a cell to edit it (Tab moves to the next
  cell). The target cells have a dropdown of step IDs.
- **Ctrl+C / Ctrl+V** copy and paste rows, including to and from Excel. A header row in the pasted data is
  recognised if present; otherwise the columns are read in the order above. Pasted IDs that clash get new ones.

**Diagram**
- **Generate workflow** (F5) lays everything out automatically and fits it to the window. Later table edits update
  the diagram right away.
- Drag shapes; the arrow keys nudge them (Shift = 10 px). Moved shapes stay where you put them.
- **Select several shapes:** Ctrl+click or Shift+click them (click again to take one out), drag a box around them
  on empty space (Ctrl+drag or Shift+drag adds to the selection), or select several rows in the table. Drag any of them or use the arrow keys to move them together.
  Delete, the colours, Reset style and Return to auto position apply to all of them, and Ctrl+Z undoes it in one
  step.
- **Layout:** Diagram → Layout (or the toolbar) switches between top to bottom and left to right. In left-to-right
  diagrams the threads are stacked downwards. Switching re-places every shape.
- **Arrows:** click an arrow to select it. Drag its white square handles to move parts of it sideways, and drag its
  label to move the label. Right-click → **Reset arrow path** (or the panel button) goes back to the automatic
  route. Generate workflow also resets the paths.
- Select a shape and drag its blue **+** handle onto another shape to **connect** them. For a condition you choose
  the Yes or No branch.
- Right-click empty space to **add a step** there. Right-click a shape to rename it, insert a step after it, delete
  it or change its colours. Right-click an arrow to change its label or colour, or delete it.
- **Delete** removes the selected step or arrow. Double-click renames a step or relabels an arrow.
- The panel under the diagram sets size, font, colours and arrow labels.
- **Zoom:** Ctrl+mouse wheel (zooms around the cursor), the toolbar buttons, Ctrl+= / Ctrl+- / Ctrl+0, or **Fit**.

**Style** (two levels):
- **Diagram → Style…** sets the look of the whole diagram:
  - background colour
  - default font size and text colour
  - fill and outline colour for each step type, and optionally a font size for each type (blank = the general size)
  - arrow colour, plus label size and colour
  - spacing: between steps along the flow, between shapes side by side, between threads, and how far loop-back
    arrows keep from the shapes. Shapes you moved by hand stay put; F5 re-places everything.

  **Apply** previews the change, **Reset to defaults** restores the built-in look. The style is saved in JSON files
  and is used in every export. A transparent PNG is still available in the PNG options.
- The panel under the diagram overrides one shape (size, font size, colours) or one arrow (label, label size,
  colour). An override always wins over the diagram style. **Reset style** goes back to the diagram style.

**Undo:** Ctrl+Z / Ctrl+Y (or Ctrl+Shift+Z) undo and redo any table or diagram change.

**Files**
- **Save table / Import table:** JSON saves the table *and* your diagram adjustments; CSV saves only the table.
  `examples/order_process.csv` is a sample.
- **Export:**
  - PNG lets you choose the scale (1×–4×) and a transparent background.
  - SVG, PDF and EPS are vector formats, written directly with no extra tools needed (no Ghostscript).

## Command line

With arguments, `python -m workflowgen` exports without opening a window (Tk isn't needed), e.g. for scripts or CI:

```sh
python -m workflowgen examples/retry_loop.csv -o retry.svg
python -m workflowgen flow.json -o flow.png --scale 3 --transparent
python -m workflowgen flow.csv -o flow.pdf --direction horizontal
python -m workflowgen flow.csv --check          # list the problems; exit code 1 if there are any
```

- The format comes from the output suffix (`.png`, `.svg`, `.pdf`, `.eps`) or from `--format`.
- JSON files keep the adjustments made in the app (positions, styles, arrow paths). `--relayout` lays everything out
  again, like F5 in the app, but keeps the styles.
- Problems found by the checks are printed as warnings. `--strict` doesn't export at all if there are any (exit code
  1). Errors such as a missing file exit with code 2.
- After `pip install -e .`, the same command is also available as `workflowgen-export`.

## Tests

```
python -m pytest
```
