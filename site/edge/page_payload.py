"""The data passed to the existing templates, stored independently of the HTML."""

import json

from markupsafe import Markup


FILING_LINK = ("category", "cat_url", "pdf", "url", "year")
FILING_SUMMARY = FILING_LINK + ("_access", "_faculty", "_hosp", "_innov", "_naac", "_phd", "_phd_pt",
                               "_rank", "_research", "_research_pt", "_sdg", "_shares", "_spend_ps",
                               "_startups", "_tot")


def template_data(value, filing_fields):
    if isinstance(value, Markup):
        return {"@markup": str(value)}
    if isinstance(value, (list, tuple)):
        return [template_data(item, filing_fields) for item in value]
    if not isinstance(value, dict):
        return value
    if "vals" in value and "college" in value:
        # Tables are already prepared separately. Keep filing summaries and their source links.
        value = {key: value[key] for key in filing_fields} | {"college": college_summary(value["college"])}
    if any(not isinstance(key, str) for key in value):
        return {"@pairs": [[key, template_data(item, filing_fields)] for key, item in value.items()]}
    return {key: template_data(item, filing_fields) for key, item in value.items()}


def college_summary(college):
    return {key: college[key] for key in ("name", "url", "city", "state", "slug")}


def page_context(template, context):
    filing_fields = FILING_LINK
    if template in ("college.html", "college_cat.html"):
        filing_fields = FILING_SUMMARY
        college = context["c"]
        context["c"] = college | {"filings": [{key: filing[key] for key in ("year", "url", "_naac")}
                                               for filing in college["filings"]]}
        if "same_state" in context:
            context["same_state"] = [college_summary(college) for college in context["same_state"]]
    elif template == "filing.html":
        context["c"] = college_summary(context["c"])
    elif template == "colleges.html":
        context["cs"] = [college_summary(college) for college in context["cs"]]
    elif template == "category_year.html":
        context["metrics"] = [{key: metric[key] for key in ("key", "label")}
                              for metric in context["metrics"]]
    elif template == "metric.html":
        context["others"] = [{key: metric[key] for key in ("key", "label")} for metric in context["others"]]
    return template_data(context, filing_fields)


def decode(data):
    def restore(value):
        if value.keys() == {"@markup"}:
            return Markup(value["@markup"])
        if value.keys() == {"@pairs"}:
            return dict(value["@pairs"])
        return value

    return json.loads(data, object_hook=restore)
