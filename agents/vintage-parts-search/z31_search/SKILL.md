---
name: z31_search
description: Search for Nissan 300ZX (Z31, 1984-1989) parts across known-good vendor sites. Use when the user asks to find, price, or locate Z31 parts or Z31-specific vendors.
---

# Z31 Parts Search

Search across the known-active Z31 parts vendors. All vendors below were verified active with working search endpoints as of 2026-12-03.

## Vendors and Search URIs

Append the URL-encoded search term to the URI.

### Z-car specialists
- Motorsport Auto (MSA) / The Z Store: `https://www.thezstore.com/search?q=`
- Z Car Source: `https://www.zcarsource.com/search?q=`

### OEM Nissan parts
- NissanParts.cc: `https://www.nissanparts.cc/search?q=`

### General parts retailers
- Advance Auto Parts: `https://shop.advanceautoparts.com/web/PartSearchCmd?searchTerm=`
- Rock Auto: `https://www.rockauto.com/catalog/searchresults.php?q=`
- Car-Part.com (used / recycled parts): `https://www.car-part.com/cgi-bin/search.cgi?q=`
- Autohaus Arizona: `https://www.autohausaz.com/pn/search?q=`

### Performance / racing
- JEGS: `https://www.jegs.com/search?q=`
- Summit Racing: `https://www.summitracing.com/search?keyword=`
- Stillen: `https://www.stillen.com/search?q=`
- SFX Performance: `https://www.sfxperformance.com/search?q=`
- TopEnd Performance: `https://www.topendperformance.com/search?q=`

### Lifestyle + parts
- JC Whitney: `https://www.jcwhitney.com/search?query=`

## How to search

1. Pick the vendor(s) appropriate to the part type. Prefer Z-car specialists first for Z31-specific items; use general retailers for common wear items.
2. URL-encode the search term (spaces -> `+` or `%20`).
3. Fetch with `web_extract` or open in the user's browser.
4. Report part number, price, availability, and link.

## Pitfalls

- AutoZone is excluded: its site blocks automated search extraction.
- eBay Motors is excluded: general marketplace, not a dedicated Z31 vendor.
- Jim Wolf Technology is excluded: no public search endpoint (phone/consultation only).
- Rock Auto search may work better by browsing their catalog tree than by free-text query for some parts.
- Car-Part.com is a used-parts aggregator; results list salvage yards, so condition/mileage varies.

## Verification

To sanity-check that a vendor endpoint still works, fetch the search URI with a common term like `alternator` and confirm a results page (not a captcha/block page).
