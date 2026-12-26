# Murdoku Companion

Build and play deduction puzzles in the browser. Start with a blank board, import puzzle JSON or scan pages into the local authoring desk.

## License

The [MIT License](LICENSE) applies to the original software code in this repository.

Puzzle content, including case definitions, clues, maps and character portraits, is excluded from this license. Third-party assets are also excluded. This includes the cases in `local-cases/` and the portraits in `public/people/`. Those materials remain subject to their respective owners' terms.

## Run locally

```sh
npm install
npm run dev
```

The dev server uses port 5180. You can play, edit and import cases without the authoring server. Run `npm test` for puzzle-rule tests and `npm run build` to check the production bundle.

## Scan a book

To scan, start the authoring API on port 5181 in a second terminal. Use a Python environment with OpenCV and NumPy.

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install numpy opencv-python
npm run authoring
```

**Create case** can invoke a local coding agent on your selected images. The agent may use its configured cloud service. Set `MURDOKU_AGENT_CMD` to choose the command. With no override the server looks for `cursor-agent`, `agent`, `claude` or `codex` on your PATH. Without a CLI the run waits for manual review. See [the authoring guide](authoring/AGENT.md) for the files used during review.

1. Open **Digitize case** on the Mac. For [Continuity Camera](https://support.apple.com/en-us/102546), lock the iPhone near the Mac. Choose **Start camera** and allow access. Select the iPhone if needed. The scanner remembers manual choices. **Test sound** plays the completion cue through your Mac’s current audio output without opening the camera.
2. Hold the iPhone upright and fit the map and small diagram in the preview. Continuity Camera starts in portrait. Only **Rotate view** changes the preview orientation, and it carries over to the people page and retakes. When you hear one note or see **Board captured**, move to the people page. Keep the phone in the same orientation.
3. Include all the portraits and bottom clues. Hold steady for about a second. The scanner keeps the sharpest of four steady frames, plays two rising notes and stops the camera. **Capture now** is an optional fallback. In review, inspect the orange edges, enlarge or rotate the people photo, retake either page or add separate clues.
4. **Create case** saves the selected pages and starts the local authoring pipeline. The configured agent handles uncertain boundaries, object identification and clue transcription. Review the result on the desk before adding it to the library.

The scanner requests a native frame and uses the widest zoom the phone makes available to the browser. If the page feels too close, on supported Macs you can also open the [Video menu](https://support.apple.com/en-us/105117) while the camera is active, turn off Center Stage, hover over the preview and drag the zoom slider left.

Yellow outlines mean both panels were found but a quality check failed. Green means the scanner is counting steady frames. After repeated yellow outlines, you can put the phone down and read the last check. **Save last frame** downloads the original camera image for troubleshooting. The scanner holds that sample in memory until a frame passes or the board camera closes.

The browser sends camera frames to the local OpenCV server for temporary analysis. Previewing a scan does not create a run or start an agent. Live capture currently expects two complete rectangular grids. Test the detector with `python3 -B async-pipeline/tools/test_board_geometry.py` in the Python environment with OpenCV and NumPy.

### Manual AI

Use an image-capable chat with the local scanner. This mode requires no AI key, agent installation or hosted backend. After capturing the pages, choose **Manual AI** before **Create case**. This mode is selected automatically when the scanner finds no local agent.

1. Check **Preview image** for any private details. Choose **Copy prompt** and paste into your chat. Choose **Copy image** and paste into the same message. Use **Save image** to attach the picture if clipboard access is unavailable.
2. Paste the complete reply into Murdoku and choose **Review case**. The scanner checks the response, crops portraits from the local people page when coordinates are provided, and runs the solver locally.
3. Check the map and clues. Use **Prepare correction** to ask the same chat for a revised reply, or **Add to library** to save the case. Only share pages you are comfortable sending to the chat provider.

## Current features

- Draw an irregular grid, tap or drag to paint rooms, and place default or custom object types.
- Choose artwork and occupancy per object type. Chair, bed, desk, TV, and plant use illustrated PNGs; adjacent table or carpet cells join into one surface. Wall objects use bars on clickable edges; windows are limited to outside walls and leave the cell open.
- Work through named setup tabs to enter people, clues, and explicit empty row, column, or room counts.
- Play directly on the deduction grid. Hold Shift for the map. Type lowercase initials for pencil marks, uppercase to confirm, X for empty and O for occupied or a single candidate’s Only mark.
- Select a row, column or area, then type an initial or click a letter to add that guess across the selection. Shift-click a second number on the same axis for a range. Both uppercase and lowercase pencil here. Undo reverses the whole pass.
- Existing guesses and circles stay in place. Bulk penciling skips Xs, blocked cells, Only marks and confirmed placements. Click a cell to edit it individually, or press Escape to clear the highlight. Click a portrait to highlight that person's marks.
- Pirate maps distinguish each deck from open Water. Select **At sea** to highlight both or **On land** for the rest. For a Ghost Frigate, choose the top left cell of its deck. Use × to cross out a position and ↶ to restore it. You can still try a crossed-out position.
- See basic conflicts for confirmed placements.
- Save a checkpoint, create multiple named hypotheses from it, and switch between their separate deduction states. Each branch has undo/redo; a hypothesis can be applied to Main or discarded. Reset notes is undoable.
- Autosave the case and deduction marks in this browser.
- Digitize a case from the camera, preview the illustrated map, and correct it with the local agent.

Older puzzle JSON and browser saves are upgraded when loaded.
