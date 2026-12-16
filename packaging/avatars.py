"""Draws the faces of meeting members into src/papermap/web/static/avatars (our own artwork, no third party).

Run it again after changing a shape: python packaging/avatars.py
"""
from pathlib import Path

OUT = Path(__file__).parents[1] / "src/papermap/web/static/avatars"
SKIN = ["#F8D9C0", "#EDBE9B", "#D69A6E", "#A86B45", "#7A4A30"]
INK = "#2B2A33"

# hair: (behind the head, in front of the head); {h} is the hair colour
HAIR = {
    "short": ("", "M29 43C26 20 40 14 52 15C66 15 74 24 71 43C69 36 66 32 62 30C52 34 40 33 34 31C31 34 30 38 29 43Z"),
    "side": ("", "M29 45C25 22 38 13 54 15C68 16 74 27 71 45C69 37 67 33 64 30C54 31 44 28 40 23C39 30 32 33 29 45Z"),
    "bob": ("M27 66C21 30 32 13 50 13C68 13 79 30 73 66C66 70 62 66 62 60L38 60C38 66 34 70 27 66Z",
            "M30 44C29 26 38 19 50 19C62 19 71 26 70 44C67 36 62 32 50 32C38 32 33 36 30 44Z"),
    "long": ("M25 84C20 34 30 12 50 12C70 12 80 34 75 84C66 88 60 82 60 74L40 74C40 82 34 88 25 84Z",
             "M30 46C28 26 40 18 48 19C46 30 38 34 30 46ZM70 46C72 26 60 18 47 19C50 31 62 34 70 46Z"),
    "bun": ("M50 2A10 10 0 1 1 49.9 2Z", "M29 44C27 22 39 15 50 15C61 15 73 22 71 44C68 34 61 28 50 28C39 28 32 34 29 44Z"),
    "curly": ("M28 48a9 9 0 0 1-2-16a10 10 0 0 1 9-14a11 11 0 0 1 17-5a11 11 0 0 1 16 6a10 10 0 0 1 7 15a9 9 0 0 1-3 14Z",
              "M30 40a6 6 0 0 1 5-9a6 6 0 0 1 9-3a7 7 0 0 1 11 0a6 6 0 0 1 10 3a6 6 0 0 1 5 9C70 24 62 18 50 18S30 24 30 40Z"),
    "pony": ("M64 20C84 18 90 40 82 66C76 62 76 48 68 38Z", "M29 44C26 22 38 14 51 15C65 15 74 24 71 44C69 34 62 29 56 26C46 34 34 33 29 44Z"),
    "bald": ("M30 46C27 46 27 54 31 56L69 56C73 54 73 46 70 46Z", ""),
}
EXTRA = {
    "glasses": f'<g fill="#fff" fill-opacity=".35" stroke="{INK}" stroke-width="1.8"><circle cx="42" cy="46" r="6.3"/><circle cx="58" cy="46" r="6.3"/><path d="M48.3 46h3.4" fill="none"/></g>',
    "square": f'<g fill="#fff" fill-opacity=".35" stroke="{INK}" stroke-width="1.8"><rect x="35" y="41" width="13" height="10" rx="2.5"/><rect x="52" y="41" width="13" height="10" rx="2.5"/><path d="M48 45h4" fill="none"/></g>',
    "beard": '<path d="M31 48C31 66 40 70 50 70S69 66 69 48C67 55 62 56 57 55C53 53 47 53 43 55C38 56 33 55 31 48Z" fill="{h}"/>',
    "moustache": '<path d="M42 56C45 52 49 53 50 54C51 53 55 52 58 56C54 58 52 57 50 56C48 57 46 58 42 56Z" fill="{h}"/>',
    "earrings": '<g fill="#F2C14E"><circle cx="30.5" cy="54" r="2"/><circle cx="69.5" cy="54" r="2"/></g>',
}
TOP = {
    "coat": '<path d="M12 100C12 80 30 74 50 74S88 80 88 100Z" fill="#FBFBF8"/><path d="M41 73L50 90L59 73Z" fill="{c}"/><path d="M41 73L36 80L48 100M59 73L64 80L52 100" fill="none" stroke="#C9CCD3" stroke-width="1.8"/>',
    "tee": '<path d="M12 100C12 80 30 74 50 74S88 80 88 100Z" fill="{c}"/><path d="M40 74C42 82 58 82 60 74" fill="none" stroke="#fff" stroke-opacity=".5" stroke-width="2"/>',
    "roll": '<path d="M12 100C12 80 30 74 50 74S88 80 88 100Z" fill="{c}"/><rect x="39" y="66" width="22" height="11" rx="4.5" fill="{c}" stroke="#000" stroke-opacity=".12"/>',
    "shirt": '<path d="M12 100C12 80 30 74 50 74S88 80 88 100Z" fill="{c}"/><path d="M41 71L50 80L44 87L36 76ZM59 71L50 80L56 87L64 76Z" fill="#fff"/>',
}
# background, skin, hair style, hair colour, top, its colour, extras, smile
PEOPLE = [
    ("#CFE3F5", 0, "short", "#3A2E2A", "coat", "#4F7CAC", ["glasses"], 1),
    ("#F6D9D5", 1, "bob", "#2A2327", "shirt", "#C8553D", [], 1),
    ("#DDEBD0", 2, "curly", "#2B1F1B", "tee", "#5B8E7D", [], 2),
    ("#FBE7B8", 0, "bun", "#7B4B2A", "roll", "#D98E04", ["earrings"], 1),
    ("#E2DAF3", 3, "short", "#1E1A1C", "shirt", "#6C5B9E", ["beard"], 1),
    ("#D3EDEA", 1, "long", "#4A2C1D", "coat", "#2A9D8F", [], 2),
    ("#F3E0CF", 0, "bald", "#B9B4AE", "roll", "#5A6B7B", ["square"], 1),
    ("#D7DDF6", 1, "side", "#1F1D24", "tee", "#3D5A98", ["square"], 2),
    ("#F9DCE6", 0, "pony", "#C98A3C", "tee", "#C75B7A", [], 2),
    ("#E6E8D2", 4, "curly", "#15110F", "coat", "#8A9A5B", ["glasses"], 1),
    ("#D5E8F0", 2, "bob", "#1C1719", "roll", "#37718E", ["earrings"], 1),
    ("#F5DFC0", 1, "side", "#6B3F22", "coat", "#B5651D", ["moustache"], 1),
    ("#DCE9DF", 0, "long", "#B5502B", "shirt", "#3F7D58", ["glasses"], 1),
    ("#EADCEB", 3, "bun", "#231815", "coat", "#8E4585", [], 2),
    ("#E0E4E8", 1, "short", "#8D8F94", "shirt", "#4A5560", ["glasses"], 1),
    ("#FCE1C8", 4, "bald", "#1B1513", "tee", "#E07A3F", ["beard"], 2),
    ("#D4E6D9", 0, "side", "#D9A441", "roll", "#2F6B4F", [], 1),
    ("#F1DAD0", 2, "pony", "#33211A", "coat", "#A8483E", ["glasses"], 1),
    ("#DAE0F2", 0, "curly", "#8A4B2B", "shirt", "#4C5FA8", [], 2),
    ("#EFE6C6", 1, "bob", "#8B8D91", "roll", "#9A7B2F", ["square"], 1),
]


def person(bg, skin, style, hair, top, colour, extras, smile):
    s, (back, front) = SKIN[skin], HAIR[style]
    mouth = "M44 57Q50 62 56 57" if smile == 1 else "M43.5 56.5Q50 65 56.5 56.5Z"
    parts = [f'<rect width="100" height="100" fill="{bg}"/>']
    if back:
        parts.append(f'<path d="{back}" fill="{hair}"/>')
    parts += [f'<rect x="43" y="58" width="14" height="22" rx="7" fill="{s}"/><path d="M43 66Q50 72 57 66V70Q50 75 43 70Z" opacity=".13"/>',
              TOP[top].format(c=colour),
              f'<g fill="{s}"><circle cx="31" cy="47" r="4.2"/><circle cx="69" cy="47" r="4.2"/><path d="M31 40C31 24 69 24 69 40V48C69 60 60 67 50 67S31 60 31 48Z"/></g>']
    if "beard" in extras:
        parts.append(EXTRA["beard"].format(h=hair))
    if front:
        parts.append(f'<path d="{front}" fill="{hair}"/>')
    parts.append(f'<g fill="{INK}"><circle cx="42" cy="46" r="2"/><circle cx="58" cy="46" r="2"/></g>'
                 f'<path d="M38.5 39.5Q42 37.5 45.5 39M54.500 39Q58 37.500 61.500 39.500" fill="none" stroke="{hair if style != "bald" else INK}" stroke-width="1.7" stroke-linecap="round"/>'
                 f'<path d="{mouth}" fill="{"none" if smile == 1 else "#fff"}" stroke="{INK}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>'
                 '<g fill="#E8695A" opacity=".22"><circle cx="37.500" cy="54" r="3.600"/><circle cx="62.500" cy="54" r="3.600"/></g>')
    parts += [EXTRA[x].format(h=hair) if x == "moustache" else EXTRA[x] for x in extras if x != "beard"]
    return "".join(parts)


def animal(bg, fur, ears, face, eyes=2.6, nose="#2B2A33", more=""):
    return (f'<rect width="100" height="100" fill="{bg}"/>{ears}<path d="M20 100C20 86 32 80 50 80S80 86 80 100Z" fill="{fur}"/>'
            f'<ellipse cx="50" cy="54" rx="29" ry="27" fill="{fur}"/>{face}'
            f'<g fill="{INK}"><circle cx="39" cy="51" r="{eyes}"/><circle cx="61" cy="51" r="{eyes}"/></g>'
            f'<path d="M46.500 59.500h7L50 63.500Z" fill="{nose}" stroke="{nose}" stroke-linejoin="round"/>'
            f'<path d="M50 64V66M44 67Q47 70 50 66.500Q53 70 56 67" fill="none" stroke="{INK}" stroke-width="1.6" stroke-linecap="round"/>{more}')


def two(shape):
    return shape + f'<g transform="translate(100 0) scale(-1 1)">{shape}</g>'


ANIMALS = [
    animal("#D8E9E4", "#E58A45", two('<path d="M23 48L25 14L48 32Z" fill="#E58A45"/><path d="M28 36L29 22L39 31Z" fill="#5A3322"/>'),
           two('<path d="M21 56C26 78 42 81 50 81V62C42 62 36 52 21 56Z" fill="#FFF6EC"/>')),
    animal("#F3E3F0", "#8D93A1", two('<path d="M23 48L26 16L46 31Z" fill="#8D93A1"/><path d="M29 36L30 24L39 31Z" fill="#F0B7BE"/>'),
           '<ellipse cx="50" cy="66" rx="13" ry="10" fill="#F4F4F2"/>', nose="#D9707D",
           more='<path d="M28 62L16 60M28 67L17 69M72 62L84 60M72 67L83 69" stroke="#5C6270" stroke-width="1.400" stroke-linecap="round"/>'),
    animal("#DDEBC8", "#FAFAF7", two('<circle cx="27" cy="31" r="10.500" fill="#2E2D33"/>'),
           two('<ellipse cx="38" cy="51" rx="8" ry="9.500" transform="rotate(24 38 51)" fill="#2E2D33"/><circle cx="39" cy="51" r="4" fill="#fff"/>')),
    animal("#FBE3C9", "#9A6A45", two('<circle cx="27" cy="32" r="10.500" fill="#9A6A45"/><circle cx="27" cy="32" r="5.500" fill="#D9AE86"/>'),
           '<ellipse cx="50" cy="65" rx="14" ry="11" fill="#E8CBA8"/>'),
    animal("#D6E2F4", "#F2EDE8", two('<path d="M30 36C20 10 30 0 36 6C43 12 43 26 43 34Z" fill="#F2EDE8"/><path d="M33 30C28 14 32 9 35 12C39 17 39 25 39 31Z" fill="#F2B8BE"/>'),
           "", nose="#E08792"),
    # an owl: round eyes and a beak in place of nose and mouth
    '<rect width="100" height="100" fill="#E9E1F4"/><path d="M22 100V46C22 26 34 24 50 24S78 26 78 46V100Z" fill="#7A5C48"/><path d="M22 44L24 17L42 28ZM78 44L76 17L58 28Z" fill="#7A5C48"/>'
    '<path d="M34 100C32 78 38 70 50 70S68 78 66 100Z" fill="#E6D2B5"/><g fill="#FFF8EA"><circle cx="38" cy="49" r="13"/><circle cx="62" cy="49" r="13"/></g>'
    f'<g fill="{INK}"><circle cx="39" cy="49" r="5"/><circle cx="61" cy="49" r="5"/></g><g fill="#fff"><circle cx="41" cy="47" r="1.600"/><circle cx="63" cy="47" r="1.600"/></g><path d="M45 57H55L50 67Z" fill="#E9A23B"/>'
    '<path d="M42 82Q45 86 48 82M52 82Q55 86 58 82M45 91Q48 95 51 91" fill="none" stroke="#B4926A" stroke-width="1.800" stroke-linecap="round"/>',
]

if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for i, art in enumerate([person(*p) for p in PEOPLE] + ANIMALS, 1):
        (OUT / f"{i:02d}.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">{art}</svg>\n', encoding="utf-8")
