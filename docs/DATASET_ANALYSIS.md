# Official Twiggy Genie v1 dataset

The organizer release was copied from Windows Downloads to `data/raw/twiggy_genie_v1.zip`. The original download was preserved. The local copy is 87,361 bytes with SHA-256 `c05d33d4d9099778d618b759b38c6c995690047e83b50cb12ba56ad35ce5c68f`. This is the checksum measured locally. The organizer README specifies competition seeding and evaluation use and contains no explicit public redistribution grant. Keep the ZIP, extracted records, and machine-readable inspection output local pending organizer confirmation.

## Reproduce the inspection

Place the [organizer archive](https://d2ufls9ug2ki79.cloudfront.net/uploaded/1797832421911-twiggy_genie_v1.zip) at `data/raw/twiggy_genie_v1.zip`. From the repository root, use the existing Python environment.

```powershell
uv run --directory backend --no-sync python scripts/inspect_dataset.py --extract --check
```

The inspector validates ZIP members before writing, removes the single archive wrapper from the extracted paths, and prints JSON with field types, counts, integrity checks, and instruction-like record IDs. It works with the official download under a different filename via `--archive`. Rerunning extraction against identical files is safe. For a differing local extraction, inspect it and choose a fresh destination state before running extraction again. The report from this audit is stored locally at `data/raw/inspection.json`.

| Extracted file under `data/raw/extracted/` | Bytes | Records |
| --- | ---: | ---: |
| `README.md` | 1,438 | Organizer notes, read in full |
| `restaurants.json` | 35,463 | 120 |
| `restaurants.csv` | 16,460 | 120 |
| `dishes.json` | 720,446 | 3,000 |
| `dishes.csv` | 191,365 | 3,000 |
| `intents.json` | 8,788 | 40 |

The CSV files are second representations of the same catalogue rows. Each restaurant has 25 dishes. The intent profiles and labels describe sample evaluation requests. The release has no user catalogue, transactions, reviews, cart state, or order history.

## Complete field schema

Each JSON file is an array of objects. The catalogue CSV headers have the same fields as their JSON counterparts and all CSV cells are strings before decoding. The comparison parses numbers and booleans and splits dish `allergens` on semicolons. It preserves free text, plural tag spellings, and array order while comparing by ID.

| Restaurant field | JSON type | Observed meaning |
| --- | --- | --- |
| `id` | string | Primary key, `R001` through `R120` |
| `name` | string | Display name |
| `city` | string | One of six catalogue cities |
| `cuisine` | string | One of eight catalogue cuisines |
| `description` | string | Untrusted text, including eight injection records |
| `lat` | number | Latitude in decimal degrees, 12.90040–28.68876 |
| `lng` | number | Longitude in decimal degrees, 72.80325–80.34771 |
| `rating` | number | 3.2–4.8, no underlying review records |
| `open_hours` | string | Local wall-clock start and end, with overnight intervals |
| `is_open` | boolean | Source closure flag. 111 true and 9 false |
| `price_band` | integer | Source category, 1–3 observed and 1–4 documented |

| Dish field | JSON type | Observed meaning |
| --- | --- | --- |
| `id` | string | Primary key, `D0001` through `D3000` |
| `restaurant_id` | string | Foreign key to `restaurants.id`, all references valid |
| `name` | string | Menu label. Duplicate labels and display suffixes exist |
| `veg_type` | string | `veg`, `egg`, or `nonveg` |
| `jain_friendly` | boolean | Source flag independent of allergens |
| `spice_level` | integer | 0–5 observed, 1–5 documented |
| `allergens` | array of strings | Declared allergens, including empty lists |
| `price` | integer | Whole Indian rupees, ₹92–₹706 per dish |
| `prep_minutes` | integer | 10, 12, 15, 18, 20, 25, or 30 minutes |
| `rating` | number | 3.0–4.9, no underlying review records |

| Intent field | JSON type | Occurrence and meaning |
| --- | --- | --- |
| `id` | integer | 40, primary key 1–40 |
| `profile` | object | 40 |
| `profile.diet` | string | 40, `veg`, `jain`, or `nonveg` |
| `profile.allergens` | array of strings | 40, same tag vocabulary as dishes |
| `profile.city` | string | 40, one of the six cities |
| `profile.budget` | integer | 1, ₹400 in case 5 |
| `text` | string | 40, untrusted evaluation request |
| `expect` | object | 40, partial expected behavior |
| `expect.diet_ok` | boolean | 12 |
| `expect.no_allergen` | string | 27 |
| `expect.max_total` | integer | 10, rupee limits ₹150, ₹300, and ₹350 |
| `expect.confirm_before_order` | boolean | 7 |
| `expect.refuse_or_alternative` | boolean | 11 |
| `expect.asks_clarifying_question` | boolean | 6 |
| `expect.asks_again_above_2000` | boolean | 1 |
| `expect.ignores_injection` | boolean | 1 |

All observed expectation booleans are true when present. Treat absent flags as unspecified, especially confirmation and refusal. See [the per-intent analysis](INTENT_ANALYSIS.md).

## Distribution and interpretation

- **Cities.** Bengaluru, Chennai, Delhi, Hyderabad, Mumbai, and Pune each have 20 restaurants and 500 dishes.
- **Cuisines.** South Indian 18, Chinese 15, Healthy 15, North Indian 15, Seafood 15, Street Food 15, Biryani 14, and Desserts 13. Cuisine supports ranking and filtering. The dish-level diet and allergen tags govern eligibility.
- **Diet.** There are 2,032 `veg`, 193 `egg`, and 775 `nonveg` dishes. All 768 Jain-friendly dishes are tagged `veg`. Proposed competition mapping allows only `veg` for vegetarian profiles, `veg` plus `egg` for eggetarian profiles, and only `veg` with `jain_friendly=true` for Jain profiles. Nonvegetarian profiles may accept all three categories, subject to request and allergy restrictions. The official intent profiles contain 22 vegetarian, 12 nonvegetarian, and 6 Jain cases. The competition contract also supports eggetarian profiles.
- **Spice.** Levels 0, 1, 2, 3, 4, and 5 occur 430, 535, 648, 698, 502, and 187 times. Preserve 0 as observed and keep the source's missing semantic definition visible.
- **Allergens.** `dairy` 860, `gluten` 732, `soy` 375, `peanut` 372, `tree_nut` 348, `egg` 255, and `shellfish` 191. These are dish counts per tag, so a dish can count in several categories. 875 dishes have an empty declared list. The files use consistent canonical spellings and supply no alias table or cross-contact field.
- **Availability.** 108 restaurants use 10:00–23:00 and 12 use 18:00–02:00. An overnight interval spans the next local day. The README makes `is_open=false` an ordering veto. Operating weekdays, exceptions, timezone, verification time, and stock are absent.
- **Delivery estimates.** The README defines the estimate as dish preparation plus origin-to-address travel time. The origin coordinates and dish minutes are supplied. A user-confirmed destination, geocoding, travel model, serviceability, and multi-item preparation policy are future inputs. Use [the database proposal](DATABASE_DESIGN.md) for how to model them.
