# Customize your studio

Edit [profile.json](./profile.json) in GitHub and commit to main. The workflow reads this file on each refresh. Keep the five section keys and put them in your preferred order. The items listed in `open` start expanded. Visitors can toggle each one.

- Change `name`, `role`, `focus`, `about` and `contacts` for your bio and links. The name also controls the lightbox. Use HTTPS links or mailto addresses you want to publish.
- Leave `city` blank to use your GitHub public location. An optional Actions variable `STUDIO_CITY` takes precedence. City and region work best for ambiguous names.
- Use an empty `stack` array to calculate primary language percentages by public non-fork repository count. To choose your own stack, set it to `["Rust","Python","Docker","AWS"]` or another list.
- Edit any entry in `projects`. The `repo` value is a public repository under ismonov. Use `title` and `description` to describe your work. Leave either empty to use the repository name or GitHub description. Add, reorder or remove entries as needed.
- For `icon`, use `terminal`, `chip`, `cloud`, `graph`, `folder` or `tea`. All six [SVGs](./icons) can be reused independently. Add more self-contained SVG files there and use their filenames without the .svg extension. Avoid scripts, links and remote references in icons.
- The accent color is a hex code for the room and browser view. The main README uses each visitor's GitHub theme so its text stays selectable.
- Edit only the content outside the two studio markers if writing directly in README.md. The workflow regenerates the content inside them. The old GIF and v3 card images are unused.

The workflow tries every half hour and on changes to settings, the renderer or icons. It posts a bot commit to main when output changes. Both room clocks advance from the saved time while the image is open. The clocks can lag because the README cannot read a visitor’s device clock. Reduced motion freezes the SVG animation. The weather line shows the sample time separately. A network failure can leave the previous data in place. Use [Actions](https://github.com/ismonov/ismonov/actions) to check results or run it manually.

GitHub public search supplies commits and pull requests for the last 365 days. Stars are the sum received by public repositories owned by ismonov. Repositories and followers come from the public profile. The calendar shows GitHub contributions over 365 days, a different measurement from a search for commits. The current streak ends on the calendar's last date. The best streak covers this calendar window. Values can change after indexing. A dash means data was unavailable.

## Browser version

Serve the project root with `python3 -m http.server 8000 --bind 127.0.0.1` and visit http://127.0.0.1:8000/ to use index.html. It reads the same configuration and data, displays a clock with seconds, requests public statistics on load and every five minutes, and requests local weather every fifteen minutes while visible. Manual refresh is available. No private tokens are needed. GitHub can throttle public requests, and network restrictions may prevent access. When a request fails the last sample remains visible with its timestamp. The page has no analytics. The browser requests GitHub public data, your avatar and Open-Meteo city weather. The profile location and new commits in the room follow the most recent successful workflow generation. Reload after editing config.

Run `python3 studio/render.py` to refresh locally with Python 3.10+ and system timezone data. The renderer requires network access. Open-Meteo and GeoNames supply weather and city data for personal use. See [Open-Meteo terms](https://open-meteo.com/en/terms) before commercial use.
