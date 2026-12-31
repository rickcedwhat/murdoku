# Murdoku Companion

Build and play deduction puzzles in the browser. Start with a blank board, import puzzle JSON or scan pages into the local authoring desk.

## License

The [MIT License](LICENSE) applies to the original software code in this repository.

Third-party puzzle content and artwork remain subject to their owners' terms.

## Bring your own book

An empty library starts with **Lantern Night**, an original four-person tutorial. The shared artwork lives in `public/objects/`, `public/areas/` and `public/terrain/`. These are the only public folders copied into a production build. Keep scans, puzzle JSON, translations, solutions and portraits out of those folders.

Keep imports in `local-cases/`, portraits in `public/people/` and private scanner references in `async-pipeline/fixtures/`. Git ignores these paths and the authoring run and library folders. The local dev server can still serve private files. Keep it on a trusted machine. Use the app's JSON import to play your own cases.

**Updating an older checkout** — Back up these folders outside the checkout before pulling. Git can delete previously tracked copies during the update. Restore your personal files to the same paths afterward. Existing browser saves stay in place, but portraits linked by path require the local image files.

For local development, restore portraits under `public/people/` with their original subfolders. Production builds still exclude them. On a private deployment, configure the web server to serve `/people/` from the restored portrait directory separately, with access restricted to the owner. Keep these files out of the shared build and any public deployment. Earlier Git revisions still contain book materials.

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

Before **Create case**, choose **Manual AI** or an installed agent. Automatic identification may send your pages to the agent’s provider. The scanner lists a configured custom command first, followed by available executables from `cursor-agent`, `agent`, `claude` and `codex`. It remembers your selection in this browser. A missing selection falls back to manual review.

1. Open **Digitize case** on the Mac. For [Continuity Camera](https://support.apple.com/en-us/102546), lock the iPhone near the Mac. Choose **Start camera** and allow access. Select the iPhone if needed. The scanner remembers manual choices. **Test sound** plays the completion cue through your Mac’s current audio output without opening the camera.
2. Hold the iPhone upright and fit the map and small diagram in the preview. Continuity Camera starts in portrait. Only **Rotate view** changes the preview orientation, and it carries over to the people page and retakes. When you hear one note or see **Board captured**, move to the people page. Keep the phone in the same orientation.
3. Include all the portraits and bottom clues. Hold steady for about a second. The scanner keeps the sharpest of four steady frames, plays two rising notes and stops the camera. **Capture now** is an optional fallback. In review, inspect the orange edges, enlarge or rotate the people photo, retake either page or add separate clues.
4. **Create case** saves the selected pages and starts the local authoring pipeline. Check uncertain boundaries, objects and clues in the preview.

The scanner requests a native frame and uses the widest zoom the phone makes available to the browser. If the page feels too close, on supported Macs you can also open the [Video menu](https://support.apple.com/en-us/105117) while the camera is active, turn off Center Stage, hover over the preview and drag the zoom slider left.

Yellow outlines mean both panels were found but a quality check failed. Green means the scanner is counting steady frames. After repeated yellow outlines, you can put the phone down and read the last check. **Save last frame** downloads the original camera image for troubleshooting. The scanner holds that sample in memory until a frame passes or the board camera closes.

The browser sends camera frames to the local OpenCV server for temporary analysis. Previewing a scan does not create a run or start an agent. Live capture currently expects two complete rectangular grids. Test the detector with `python3 -B async-pipeline/tools/test_board_geometry.py` in the Python environment with OpenCV and NumPy.

### Check or finish a scan by hand

Capture the map and small diagram together, then the people page. Use **+ Separate clues** for another clue photo. Each page must be a JPEG or PNG up to 12 MB. Check orange edges against the printed walls.

Choose **Edit a copy in builder** to adjust the outline, rooms, furniture, people and rules. When Manual AI is waiting for its first reply, this starts from the detected rooms. After identification it copies the draft. The copy saves in the browser with its own ID and no inherited answer check. The original run stays on the desk for retries.

The geometry tests compare interior walls and room cell sets against authored cases independently of AI. To include optional private cases 26–29, run `MURDOKU_REFERENCE_ROOT=/path/to/local/checkout python3 -B async-pipeline/tools/test_board_geometry.py`. For case 29 include `START_people.jpg` alongside the board photo. The reference directory should contain the corresponding `async-pipeline/fixtures/caseNN/START/START_page.jpg` and `local-cases/NN-*.json` files.

### Automatic scanning

For Codex, run `codex login` and choose ChatGPT sign-in, then check `codex login status`. Restart the authoring service if you installed the CLI while it was running. Select **Automatic · codex** and try one case. This path needs no API key from Murdoku. Availability, image support and usage limits depend on your account and provider.

The built-in camera flow prepares a temporary image and checks a JSON reply locally. Codex runs in an ephemeral read-only sandbox with user configuration disabled. Claude is limited to Read and Cursor uses Ask mode. A sign-in failure, exhausted quota, invalid reply or timeout opens Manual AI with the saved pages. The timeout defaults to 600 seconds and can be set with `MURDOKU_AGENT_TIMEOUT`.

Only use `MURDOKU_AGENT_CMD` with a trusted local command. It retains the [file-based workflow](authoring/AGENT.md), receives the prompt on stdin, and runs with your shell permissions in `MURDOKU_JOB` with `MURDOKU_CASE` set. Keep credentials in the CLI’s own login system.

Verified with codex-cli 0.180.0-alpha.5.1 on macOS using a signed-out profile and a synthetic image. Run `python3 -B async-pipeline/tools/test_manual_ai.py` for stub CLI success, failures and recovery. A fresh free-account scan and live Claude and Cursor runs remain unverified.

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
- In **Clues**, expand **Placement check** under a person or a numbered case clue below the text box. Choose one interpretation and confirm it to enable it in **Checks**. Leave ambiguous clues as **Text only**. Editing the text clears its check, and changing a check requires confirmation again.
- Rows count from the top and columns from the left, starting at 1. Alone means no one else shares that play area. Exact empty row, column and area counts are checked when all people are placed. Checks use confirmed placements and ignore pencil marks.
- Save a checkpoint, create multiple named hypotheses from it, and switch between their separate deduction states. Each branch has undo/redo; a hypothesis can be applied to Main or discarded. Reset notes is undoable.
- Autosave the case and deduction marks in this browser.
- Digitize a case from the camera, preview the illustrated map, and correct it with the local agent.

Older puzzle JSON and browser saves are upgraded when loaded.
