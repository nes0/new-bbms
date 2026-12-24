"""The portal's colour themes. A member picks a theme and a mode (light, dark, or matching their device) from the theme
menu in the top bar; the choice is kept on their member record, so it follows them to any browser.

Each theme is a set of colour variables in static/css/site.css (`body[data-theme="<key>"]`), every one written as
`light-dark(<light>, <dark>)`; the mode picks which half applies. To add a theme, add its variables there and a line
here. Visitors who aren't logged in get the defaults.
"""

COOKIE = "theme"  # where the choice was kept before it moved to the member record: read once, then forgotten
DEFAULT = "night"
DEFAULT_MODE = "dark"

# key: (name, colours for the swatch: dark first, then light)
THEMES = {
    "night": ("Black and lime", ("#151a19", "#c3ed52"), ("#f3f5ef", "#4d7c0f")),
    "forest": ("Green and peach", ("#19251f", "#91c6a4", "#f0b48a"), ("#f5f7f3", "#24684a", "#a85520")),
}

MODES = {
    "light": "Light",
    "dark": "Dark",
    "auto": "Match my device",
}


def bar_colours(theme: str) -> tuple[str, str]:
    """The background colours (dark, light) of a theme: for the browser's or installed app's title bar."""
    _name, dark, light = THEMES.get(theme, THEMES[DEFAULT])
    return dark[0], light[0]


def _member(request):
    user = getattr(request, "user", None)
    return user if user is not None and user.is_authenticated else None


def current(request) -> str:
    member = _member(request)
    theme = member.theme if member is not None and member.theme else request.COOKIES.get(COOKIE, "")
    return theme if theme in THEMES else DEFAULT


def current_mode(request) -> str:
    member = _member(request)
    mode = member.colour_mode if member is not None else ""
    return mode if mode in MODES else DEFAULT_MODE
