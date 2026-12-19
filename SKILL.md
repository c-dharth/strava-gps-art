---
name: strava-gps-art
description: Plan a GPS art route (a drawing made by running, walking or riding) in the user's own neighborhood, from an uploaded image or a described shape, and export it as a GPX file for Strava or a watch. Use for Strava art, GPS drawing, or "run a heart/letter/animal shape near me".
---

# Strava GPS art

Turn a picture or a description into a route the person can actually run or ride on
their local streets, so their recorded Strava activity draws that picture.

Two scripts do the work (both in `scripts/`, Python 3, need `numpy`, `opencv-python`,
`scikit-image`, `matplotlib`, `pillow`):

- `shape_tools.py` turns an image, preset, text, or hand-written points into a
  **shape file** (one continuous line, coordinates 0..1, y pointing down).
- `make_route.py` places the shape on the map, routes it along real streets or
  paths, and writes a `.gpx` plus a `_preview.html` map comparing the ideal shape
  to the route.

## Step 1: get what you need

Ask only for what's missing, in one message:

1. **The shape**, either an uploaded image or a description ("a heart", "a cat
   sitting", "my initials SV", "a rocket").
2. **Where**, as a neighborhood, park, address or "lat,lon". This is the center
   of the drawing, not necessarily their home.
3. **Run, walk or ride**, which picks the foot or bike network.
4. **Rough distance** they want (for example 5 km or 15 mi). Default: 5 km for a
   run, 20 km for a ride.

## Step 2: make the shape file

**Uploaded image:**

```bash
python scripts/shape_tools.py image upload.png -o shape.json
```

- The default `--mode outline` traces the silhouette, which works best for
  logos, silhouettes, icons and clip art.
- For a line drawing (a signature, a stick figure) use `--mode lines`.
- If the subject comes out as the background, add `--invert`.
- To cut down on corners, raise `--detail` (0.02 to 0.04). Fewer corners is
  much easier to follow on streets.
- Photos with busy backgrounds trace badly. Suggest a simple, high-contrast image,
  or offer to draw the shape from a description instead.

**Described shape.** Pick the first option that fits:

1. A preset: `python scripts/shape_tools.py list-presets`
   (heart, star, circle, triangle, square, hexagon, arrow, lightning, house,
   tree, smile), then `python scripts/shape_tools.py preset heart -o shape.json`
2. Letters or numbers: `python scripts/shape_tools.py text "SV" -o shape.json`
   (short words of 1 to 4 characters work best).
3. Anything else: write the outline yourself as points, then clean it up:

   ```bash
   python scripts/shape_tools.py points my_points.json -o shape.json
   ```

   `my_points.json` is `{"name": "cat", "closed": true, "points": [[x, y], ...]}`,
   with x and y in 0..1 and y going down. You can also pass several strokes as
   `"points": [[[x,y],...], [[x,y],...]]` and they will be chained into one line.
   Guidelines for drawing it:
   - Draw a **bold silhouette** with 10 to 40 points, not fine detail. Exaggerate
     the features that make it recognizable (ears, tail, beak).
   - Prefer **one closed outline**. Every extra stroke adds a connecting line
     the person has to run, which shows up in the drawing.
   - Long straight edges and right angles match street grids best.

Always look at the preview PNG the script writes next to the shape file (Read it).
If it doesn't look like the thing, fix the points and run it again before going on.
Show the preview to the person and confirm the shape before routing.

## Step 3: size it and route it

First get the shape's length per km of size with a quick offline run:

```bash
python scripts/make_route.py shape.json --address "Dolores Park, San Francisco" --size-km 1 --snap none --out probe
```

`ideal_shape_km` in the output is the length at a 1 km size. Street routing adds
about 20 to 40 percent, so:

`size_km ≈ target_distance_km / (ideal_shape_km × 1.3)`

Then route it on real streets and let the script try a few sizes and angles:

```bash
python scripts/make_route.py shape.json --address "<place>" --size-km <size> \
  --activity run --snap osrm --search --out <name>
```

- `--snap osrm` uses the free OpenStreetMap foot or bike routers, with no key.
- `--snap ors` uses OpenRouteService and needs a free `ORS_API_KEY` env var.
  Use it if the OSRM servers are down.
- `--search` tries 9 size and angle combinations (about 9 requests, paced at one
  per second) and keeps the best match. Without it, a single request is made.
- `--rotate` sets the angle by hand. Lining the shape's long edges up with the
  street grid usually helps a lot.

Read the JSON summary. `match` is great, good, rough or poor. If it's rough or poor:

- make it bigger (small drawings get swallowed by block size), or
- move the center to an area with a denser grid of streets, or
- simplify the shape (higher `--detail`, or fewer points).

Open `<name>_preview.html` to check it: the dashed line is the ideal shape and the
orange line is the route.

**No network for routing?** If the routing request fails because the
environment can't reach the internet, make the GPX with `--snap none` and say so
plainly. The person gets the exact shape as straight lines to follow by eye or to
adjust in a route planner, and they can run the script with `--snap osrm` on their
own computer to get a street route.

## Step 4: hand it over

Send the `.gpx`, the preview, and a short summary: distance (km and mi), start
point, which way to go round (it starts at the first point), and the match rating.
Then tell them how to use it:

- Load the GPX into their watch or phone app (Garmin Connect, COROS, Apple
  Watch apps such as WorkOutDoors, Komoot, etc.), or into Strava's route
  tools if their account offers GPX route import, and follow it as navigation.
- Record the activity normally on Strava. The drawing appears on the map.
- Where the route has to double back along a street, that's expected. Those
  short spurs are what make corners look sharp.

## Rules to keep

- **Plan only routes to be done for real.** Never make a GPX meant to be uploaded
  as a fake activity, or help to spoof GPS. That breaks Strava's terms and
  pollutes segments and leaderboards.
- **Safety:** prefer sidewalks, paths and quiet streets. Remind them to
  follow traffic rules, keep off private property and closed areas, and not to stare
  at the watch while crossing roads.
- **Privacy:** if the drawing is centered on their home, suggest a Strava
  privacy zone, or a start point a few blocks away.
- The free routing and geocoding servers are community services: don't loop
  requests beyond what `--search` does.
