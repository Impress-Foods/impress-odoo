import re

from lxml import etree  # noqa

from odoo.tools import float_compare


def text_from_html(html_fragment, collapse_whitespace=False):
    """
    Returns the plain non-tag text from an html

    :param html_fragment: document from which text must be extracted

    :return: text extracted from the html
    """
    # lxml requires one single root element
    tree = etree.fromstring(f"<p>{html_fragment}</p>", etree.XMLParser(recover=True))

    # Remove scripts or other technical elements that should not be converted
    # into text.
    xpath_filters = [
        "//script",
        "//style",
        "//svg",
        '//*[@class="css_non_editable_mode_hidden"]',
    ]
    for xpath_filter in xpath_filters:
        for element in tree.xpath(xpath_filter):
            element.getparent().remove(element)

    content = " ".join(tree.itertext())
    if collapse_whitespace:
        content = re.sub("\\s+", " ", content).strip()
    return content


def records_changing(records, vals: dict, field_names: frozenset):
    """The records of ``records`` whose value of one of ``field_names`` ``vals``
    would change.

    Writing the value a field already has is not a change: Odoo often rewrites
    values, and a lock must not refuse those writes.
    """
    names = field_names.intersection(vals)
    if not names:
        return records.browse()

    def changes(record) -> bool:
        for name in names:
            field = record._fields[name]
            current = field.convert_to_write(record[name], record)
            new = vals[name]
            if field.type in ("float", "monetary"):
                if float_compare(current or 0.0, new or 0.0, precision_digits=6):
                    return True
            elif (current or False) != (new or False):
                return True
        return False

    return records.filtered(changes)
