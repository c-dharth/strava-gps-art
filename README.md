# strava-gps-art: a Claude skill for drawing pictures with your runs and rides

Give Claude an image, or just describe a shape ("a heart", "my initials", "a cat"),
tell it your neighborhood, and it plans a route on real streets that draws that
shape when you record it on Strava. You get a GPX file to follow on your watch or
phone, and a map preview.

## Install

**Claude Code:** copy this folder into `~/.claude/skills/strava-gps-art/`
(or `.claude/skills/` inside a project).

**Claude apps:** zip the folder and upload it as a skill under
Settings > Capabilities > Skills (if your plan and organization allow custom skills).
Street routing needs internet access from Claude's code sandbox. Without it, the
skill still makes a straight-line GPX of the exact shape.

Python requirements:

```bash
pip install numpy opencv-python scikit-image matplotlib pillow
```

## Try it

> Here's my dog's silhouette, make me a 5 km running route of it around Lake Merritt.

> Plan a 25 km bike ride that draws a lightning bolt, centered on Palo Alto.

> Spell "SV" with a run near Dolores Park, about 8 km.

## Run the scripts yourself

```bash
python scripts/shape_tools.py image dog.png -o dog.json
python scripts/shape_tools.py preset heart -o heart.json
python scripts/shape_tools.py text "SV" -o sv.json

python scripts/make_route.py heart.json --address "Dolores Park, San Francisco" \
  --size-km 1.5 --activity run --snap osrm --search --out heart
# -> heart.gpx, heart_preview.html
```

Routing uses the free OpenStreetMap OSRM servers (`--snap osrm`), or
OpenRouteService with a free key (`--snap ors`, set `ORS_API_KEY`).
Geocoding uses OpenStreetMap Nominatim. Map data © OpenStreetMap contributors.

## Be a good citizen

This plans routes you actually run or ride. Don't use it to fake activities:
that breaks Strava's terms. Follow traffic rules, keep off private property, and
consider a Strava privacy zone if you start from home.

## License

MIT
