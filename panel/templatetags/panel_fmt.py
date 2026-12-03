"""Number formatting for panel templates: English digits with thousands separators
(django.contrib.humanize isn't installed, and its output depends on the locale)."""

from django import template

register = template.Library()


@register.filter
def num(value):
    try:
        return f"{int(value):,}"
    except (TypeError, ValueError):
        return "—" if value in (None, "") else value
