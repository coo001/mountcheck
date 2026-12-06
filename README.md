# MountCheck

A museum installation desk for finding a replacement display case when a loan's original case closes. At 14:00, inventory picks B02, four meters away. Relate recommends B04 because B02's installed mount lacks the loan-specific approval. The graph also finds a way to make B02 work. Record the transfer of approved mount M01 from B01 to B02 and rerun the same 14:00 assessment. B02 becomes the recommendation, and the move survives a server restart.

## Run the demo

Use Python 3.11 or newer. In a checkout where the application lives under `app/`, start in that directory with `cd app`. All commands below run from the directory containing this README.

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python server.py
```

On Windows, use `.\.venv\Scripts\python.exe` in place of `.venv/bin/python`. If your Python launcher is named `python3`, use it for the first command.

Open **http://127.0.0.1:8765**. Keep the terminal open while using the app and press **Ctrl+C** to stop. There is one runtime dependency, `relate-db==1.5.0`. After installing it, the demo works offline and needs no API key, account, paid service, or separate database server.

## Reproduce the recommendation

1. Open **Astral Dial** at **14:00**. The three-loan summary shows why inventory's B02 pick fails each loan. Follow B02 → M02 to the missing approval. In **Refit discovery path**, follow B01 → M01 → the loan requirement (MI-01). The dashed `ACCEPTS_MOUNT` edge shows where the approved cradle can go (FC-02).
2. Under **Compatible refit**, click **Record M01 → B02** once. The demo simulates a completed physical refit. The recommendation card shows B04 at **16 m** before the refit and B02 with **M01** at **4 m** after it, for the same **14:00** start.
3. Stop and restart the server with the same command, then reload the page. The before-and-after comparison and saved refit ID persist. **Open install brief** previews the result with its loan and inspection references and offers a text download.
4. Switch to **Harbor Seal** at **14:00**. Under **Next action**, select **Check 16:00** to assess the first eligible opening. Relate recommends B10.

| State | Inventory rule | Relate recommendation |
| --- | --- | --- |
| Fresh, Astral Dial at 14:00 | B02 with M02, approval missing | B04 with M04, 16 m |
| Fresh, Astral Dial at 15:00 | B02 | B03 after the lender preview ends |
| After moving M01, Astral Dial at 14:00, including after restart | B02 with M01 | B02 with inspection MI-01, 4 m |
| Indigo Folio at 14:00 | B02 | B05 with a verified reading of 50 lux |
| Harbor Seal at 14:00 | B02 | No case available until 16:00, when B10 becomes eligible |

![MountCheck at 14:00 before the refit, showing B02's missing approval and the compatible M01 discovered in B01](screenshot.png)

## Verify with `check.py`

```sh
.venv/bin/python check.py
```

The check starts and stops local server processes on temporary stores. It checks the three-loan summary, Harbor Seal's earliest opening, the booking boundary, invalid and duplicate refits, the 14:00 recommendation change, persistence across restart, reset, and recreation from Cypher. Expect `MountCheck OK` and a zero exit status. Your demo session can stay open during this check.

## Inspect the store with Relate

After installation, use the same [Relate Python client](https://relatedb.ai/docs/guides/embed/python/) to open the bundled store in read-only mode. To inspect the demo after recording the M01 move, stop the app and change the argument from `data/mountcheck.rl` to `data/session.rl`.

```sh
.venv/bin/python - data/mountcheck.rl <<'PY'
from pathlib import Path
import sys
import relate

store = Path(sys.argv[1]).resolve(strict=True)
with relate.connect(str(store), read_only=True) as db:
    queries = [
        ("Mount approvals", """MATCH (m:Mount)-[r:VERIFIED_FOR]->(req:Requirement)
            RETURN m.id AS mount, req.name AS requirement, r.evidence AS evidence ORDER BY mount"""),
        ("B02's current mount", """MATCH (:DisplayCase {id: 'B02'})-[:FITTED_WITH]->(m:Mount)
            RETURN m.id AS mount"""),
        ("Saved refits", """MATCH (e:Refit)-[:FROM_CASE]->(src:DisplayCase)
            MATCH (e)-[:TO_CASE]->(dst:DisplayCase)
            MATCH (e)-[:MOVED_MOUNT]->(m:Mount)
            RETURN e.id AS id, src.id AS source, dst.id AS destination, m.id AS mount,
                   e.install_start AS start_minute, e.previous_pick AS previous_pick"""),
    ]
    for title, cypher in queries:
        print(title, [record.data() for record in db.execute(cypher)])
PY
```

Both files show `M01` verified for `12° tilt cradle` with `Mount inspection MI-01`. The bundle shows B02 fitted with M02 and an empty `Saved refits` list. After the demo move, the session shows B02 fitted with M01 and a refit from B01 to B02 at minute `840` (14:00), with previous pick B04 and a generated refit ID. On Windows PowerShell, start the venv's interactive Python and paste the code, replacing `Path(sys.argv[1])` with `Path("data/mountcheck.rl")` or `Path("data/session.rl")`.

## Reset or rebuild

Stop the running server before resetting. Reset restores the fictional dataset and discards the refit history for that session.

```sh
.venv/bin/python server.py --reset
.venv/bin/python server.py
```

First launch copies the included [single-file Relate store](data/mountcheck.rl) to `data/session.rl`, which holds changes between runs. The bundled copy stays available for a clean run. To build and run a separate store from [seed.cypher](data/seed.cypher):

```sh
.venv/bin/python server.py --init --store data/rebuilt.rl
.venv/bin/python server.py --store data/rebuilt.rl
```

## What Relate does

- **Trace evidence.** Cypher connects the artwork's loan and requirement to the mount actually fitted to a case, or to that case's light or security survey. Relate also retrieves overlapping reservations. Python labels the results and ranks eligible cases by distance.
- **Find a refit.** The query starts at mounts verified for the loan's requirement, traverses their current case, and follows recorded compatibility into possible destinations. The app checks the destination's availability for the one-hour installation.
- **Save and re-query.** One transaction removes the source and displaced mount connections, creates the new `FITTED_WITH` connection, and records a refit linked to the artwork, mount, source, and destination. The loan-specific verification stays attached to M01. **Executed Cypher** shows the statements and parameters in use.

The three fictional loans share 12 tabletop cases. Distances are from the demo staging point. The app models recorded conditions for a single day and the installation window is half-open. A booking that ends at 15:00 permits a 15:00 start. Gallery staff confirm physical moves and lender approval on site.

Unapproved display can cost the borrower the loan and incur preparation and return costs. The in-app loan sheets, security grades and measurements are fictional. [National Gallery loan conditions, including Costs and Cancellation or Early Termination](https://www.nationalgallery.org.uk/about-us/partnering-with-the-national-gallery/borrowing-from-the-national-gallery-loan-conditions-uk)

MountCheck uses Relate by Neo4j via its Python bindings, Python's standard library, and plain HTML, CSS, JavaScript, and SVG. OpenAI Codex (GPT) assisted with planning, implementation, tests, and drafts. Anthropic Claude reviewed the initial plan. The running app uses no AI model or AI service. [MIT license](LICENSE)
