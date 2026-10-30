# cd-usage-bar comparison page

**Not for merging.** This branch adds two test pages and a mocked API for
measuring the OSD list without a cluster (`perf/`) on top of the change
which replaces the Carbon meter chart in `cd-usage-bar` with a plain HTML/CSS
bar and a Carbon tooltip, to speed up tables with many usage bars (e.g. the
OSD list).

## Pages

- `#/usage-bar-compare` compares the current Carbon meter chart (a copy of
  `cd-usage-bar` from `upstream/main`, in `legacy-usage-bar/`) with the new
  `cd-usage-bar` side by side: thresholds and statuses, labels, narrow table
  columns (with the next cell, to show what overflows), a card with
  `width="100%"` and both tooltips kept open.
- `#/usage-bar-bench?variant=<variant>` renders an OSD-like table for
  measurements. Variants: `legacy` (Carbon meter chart), `new` (the new
  `cd-usage-bar`) and `bare` (the new bar without a tooltip, as a baseline).
  It is driven from the browser console:

  ```js
  usageBarBench.render(50); // render 50 rows, returns ms (change detection, style, layout)
  usageBarBench.update(1); // new values for all rows, like a table refresh
  usageBarBench.nodes(); // number of DOM elements of the table
  usageBarBench.clear();
  ```

  For the full picture record the call in the DevTools Performance panel.

Both pages are outside the login, so no cluster is needed. With a cluster
behind the dev server proxy, the OSD list (`#/osd`) shows the new bar with
real data.

## Running it

```bash
git fetch https://github.com/vobruba-martin/ceph wip-82358-usage-bar-perf-compare
git switch -c wip-82358-usage-bar-perf-compare FETCH_HEAD
cd src/pybind/mgr/dashboard/frontend
npm ci
npx ng serve            # add --proxy-config proxy.conf.json to use a cluster
```

Then open <http://localhost:4200/#/usage-bar-compare>.

When the dev server is started with `--ssl` and a cluster behind the proxy,
log in at `https://localhost:4200`. If the login loops back to the login page,
clear the site data of `localhost`: an old `token` cookie of another
dashboard on `localhost` takes precedence.

## Measuring the OSD list without a cluster

`perf/mock_api.py` serves a production build of the dashboard and answers
the API calls of the OSD list with 444 OSDs (12 hosts, 5–99 % usage, some
above the nearfull/full ratios 85/95 %) generated from the unit test fixture
of the OSD list. The API answers immediately, so only the work of the
browser is measured. Needs Python 3 and Chrome.

```bash
cd src/pybind/mgr/dashboard/frontend
npm ci

# production build without the change (before) and with it (after); the
# commit below this branch's two commits is the main it is based on
git switch --detach wip-82358-usage-bar-perf-compare~2
npm run build && cp -r dist/browser /tmp/usage-bar-before
git switch wip-82358-usage-bar-perf-compare
npm run build && cp -r dist/browser /tmp/usage-bar-after

# mocked API, one port per build
python3 src/app/usage-bar-compare/perf/mock_api.py /tmp/usage-bar-before 4302 &
python3 src/app/usage-bar-compare/perf/mock_api.py /tmp/usage-bar-after 4301 &
```

Then, for each build, i.e. both on port 4302 (before) and 4301 (after); the
browser keeps the page size per port:

1. Open `http://127.0.0.1:<port>/en-US/`. The mocked API reports a logged-in
   user, so the dashboard skips the login form and shows the overview.
2. Open `#/osd` and select 50 items per page.
3. In the DevTools Performance panel, start a recording with the Record
   button, reload the page, wait until the table shows its 50 rows and stop
   the recording. Don't use "Record and reload": it stops about 5 s after the
   start, before the Carbon meter chart version has finished rendering.
4. In the recording, the long task after the response of
   `api/osd?...&limit=50` is the rendering of the table. Its "Recalculate
   style" and "Layout" entries with a JavaScript initiator are the forced
   style recalculations.

### Results

Production builds of `0a9180fb4e6` (before) and `5451269e840` (after),
recorded in Chrome 158 as above, 3 runs each, median (the traces are
attached to the PR):

| | Before (Carbon meter chart) | After |
|---|---|---|
| Rendering 50 rows | 5047 ms | 1124 ms |
| Forced style recalculations | 760 | 240 |
| ... Carbon Charts (measurements and render) | ~3470 ms | 0 |
| ... `getCssVariableValue` | 355 ms | 0 |
| ... Chart.js sparklines | 790 ms | 795 ms |
| Rendering the first 10 rows | 623 ms | 228 ms |
| Long tasks while loading the page | 6101 ms | 1665 ms |
