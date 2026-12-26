"""Normalization parser converting OpenAlex Work JSON into repository-ready structures."""

from __future__ import annotations

from typing import Any, Optional


def reconstruct_abstract(inverted_index: Optional[dict[str, list[int]]]) -> Optional[str]:
    """Reconstruct plain-text abstract from OpenAlex `abstract_inverted_index`."""
    if not inverted_index or not isinstance(inverted_index, dict):
        return None
    positions: list[tuple[int, str]] = []
    for word, idxs in inverted_index.items():
        if not isinstance(idxs, list):
            continue
        for pos in idxs:
            if isinstance(pos, int):
                positions.append((pos, word))
    if not positions:
        return None
    positions.sort(key=lambda x: x[0])
    return " ".join(word for _, word in positions)


def parse_openalex_work(raw: dict[str, Any]) -> dict[str, Any]:
    """Parse a single OpenAlex Work JSON object into normalized relational dicts."""
    work_id = raw.get("id")
    if not work_id:
        raise ValueError("OpenAlex work object is missing required 'id' field.")

    # Source (from primary_location)
    primary_location = raw.get("primary_location") or {}
    raw_source = primary_location.get("source") or {}
    source_dict = None
    primary_source_id = None
    if raw_source.get("id"):
        primary_source_id = raw_source["id"]
        source_dict = {
            "id": raw_source["id"],
            "display_name": raw_source.get("display_name"),
            "issn_l": raw_source.get("issn_l"),
            "issn": raw_source.get("issn") or [],
            "type": raw_source.get("type"),
            "host_organization_name": raw_source.get("host_organization_name"),
            "is_oa": raw_source.get("is_oa"),
            "works_count": raw_source.get("works_count"),
            "cited_by_count": raw_source.get("cited_by_count"),
        }

    # Topics
    primary_topic = raw.get("primary_topic") or {}
    primary_topic_id = primary_topic.get("id")
    topics_list: list[dict[str, Any]] = []
    work_topics: list[dict[str, Any]] = []
    seen_topic_ids: set[str] = set()

    raw_topics = raw.get("topics") or []
    if primary_topic_id and not any(t.get("id") == primary_topic_id for t in raw_topics):
        raw_topics = [primary_topic] + list(raw_topics)

    for idx, t_obj in enumerate(raw_topics):
        tid = t_obj.get("id")
        if not tid or tid in seen_topic_ids:
            continue
        seen_topic_ids.add(tid)
        sub = t_obj.get("subfield") or {}
        fld = t_obj.get("field") or {}
        dom = t_obj.get("domain") or {}
        topics_list.append(
            {
                "id": tid,
                "display_name": t_obj.get("display_name"),
                "subfield_id": sub.get("id"),
                "subfield_name": sub.get("display_name"),
                "field_id": fld.get("id"),
                "field_name": fld.get("display_name"),
                "domain_id": dom.get("id"),
                "domain_name": dom.get("display_name"),
            }
        )
        work_topics.append(
            {
                "topic_id": tid,
                "score": t_obj.get("score"),
                "is_primary": (tid == primary_topic_id) or (primary_topic_id is None and idx == 0),
            }
        )

    # Open Access
    oa = raw.get("open_access") or {}
    is_oa = 1 if oa.get("is_oa") else (0 if oa.get("is_oa") is False else None)

    # Citation normalized percentile
    cnp = raw.get("citation_normalized_percentile") or {}
    cnp_value = cnp.get("value") if isinstance(cnp, dict) else None
    top1 = (
        1
        if isinstance(cnp, dict) and cnp.get("is_in_top_1_percent") is True
        else (0 if isinstance(cnp, dict) and cnp.get("is_in_top_1_percent") is False else None)
    )
    top10 = (
        1
        if isinstance(cnp, dict) and cnp.get("is_in_top_10_percent") is True
        else (0 if isinstance(cnp, dict) and cnp.get("is_in_top_10_percent") is False else None)
    )

    # Authorships
    authorships: list[dict[str, Any]] = []
    for order, auth_obj in enumerate(raw.get("authorships") or []):
        author = auth_obj.get("author") or {}
        author_id = author.get("id")
        if not author_id:
            continue
        insts = []
        for inst in auth_obj.get("institutions") or []:
            if inst.get("id"):
                insts.append(
                    {
                        "id": inst["id"],
                        "display_name": inst.get("display_name"),
                        "ror": inst.get("ror"),
                        "country_code": inst.get("country_code"),
                        "type": inst.get("type"),
                    }
                )
        raw_affs = auth_obj.get("raw_affiliation_strings") or []
        authorships.append(
            {
                "author_id": author_id,
                "author_name": author.get("display_name"),
                "orcid": author.get("orcid"),
                "author_order": order,
                "author_position": auth_obj.get("author_position"),
                "is_corresponding": bool(auth_obj.get("is_corresponding")),
                "raw_affiliation": raw_affs[0] if raw_affs else None,
                "institutions": insts,
                "countries": list(auth_obj.get("countries") or []),
            }
        )

    # Keywords
    keywords = [
        {
            "id": kw.get("id"),
            "display_name": kw.get("display_name"),
            "score": kw.get("score"),
        }
        for kw in (raw.get("keywords") or [])
        if kw.get("display_name")
    ]

    work_dict = {
        "id": work_id,
        "doi": raw.get("doi"),
        "title": raw.get("title") or raw.get("display_name"),
        "publication_year": raw.get("publication_year"),
        "publication_date": raw.get("publication_date"),
        "type": raw.get("type"),
        "cited_by_count": raw.get("cited_by_count") or 0,
        "fwci": raw.get("fwci"),
        "citation_normalized_percentile": cnp_value,
        "is_in_top_1_percent": top1,
        "is_in_top_10_percent": top10,
        "is_oa": is_oa,
        "oa_status": oa.get("oa_status"),
        "oa_url": oa.get("oa_url"),
        "primary_source_id": primary_source_id,
        "primary_topic_id": primary_topic_id,
        "abstract_text": reconstruct_abstract(raw.get("abstract_inverted_index")),
        "language": raw.get("language"),
        "counts_by_year": raw.get("counts_by_year") or [],
        "keywords": keywords,
        "data_source": "openalex",
        "raw": raw,
    }

    return {
        "work": work_dict,
        "source": source_dict,
        "topics": topics_list,
        "work_topics": work_topics,
        "authorships": authorships,
        "referenced_works": list(raw.get("referenced_works") or []),
    }


def parse_openalex_works(raw_works: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Parse a list of OpenAlex Work JSON objects, skipping malformed entries safely."""
    parsed = []
    for raw in raw_works:
        if isinstance(raw, dict) and raw.get("id"):
            parsed.append(parse_openalex_work(raw))
    return parsed


def flatten_openalex_work_full(raw: dict[str, Any]) -> dict[str, Any]:
    """
    Flatten ALL available OpenAlex bibliographic fields into a single wide dict
    for complete Excel/CSV export. Missing values are preserved explicitly as None.
    """
    ids = raw.get("ids") or {}
    biblio = raw.get("biblio") or {}
    primary_loc = raw.get("primary_location") or {}
    source = primary_loc.get("source") or {}
    oa = raw.get("open_access") or {}
    cnp = raw.get("citation_normalized_percentile") or {}
    cbpy = raw.get("cited_by_percentile_year") or {}
    pt = raw.get("primary_topic") or {}
    pt_sub = pt.get("subfield") or {}
    pt_fld = pt.get("field") or {}
    pt_dom = pt.get("domain") or {}

    authorships = raw.get("authorships") or []
    author_names: list[str] = []
    author_ids: list[str] = []
    author_orcids: list[str] = []
    corr_authors: list[str] = []
    corr_insts: list[str] = []
    inst_names: list[str] = []
    inst_ids: list[str] = []
    inst_rors: list[str] = []
    countries: list[str] = []
    raw_affs: list[str] = []

    for a in authorships:
        au = a.get("author") or {}
        aname = au.get("display_name")
        aid = au.get("id")
        aorcid = au.get("orcid")
        if aname:
            author_names.append(str(aname))
        if aid:
            author_ids.append(str(aid))
        if aorcid:
            author_orcids.append(str(aorcid))
        if a.get("is_corresponding") and aname:
            corr_authors.append(str(aname))
        for inst in a.get("institutions") or []:
            iname = inst.get("display_name")
            iid = inst.get("id")
            iror = inst.get("ror")
            if iname and iname not in inst_names:
                inst_names.append(str(iname))
            if iid and iid not in inst_ids:
                inst_ids.append(str(iid))
            if iror and iror not in inst_rors:
                inst_rors.append(str(iror))
            if a.get("is_corresponding") and iname and iname not in corr_insts:
                corr_insts.append(str(iname))
        for cc in a.get("countries") or []:
            if cc and cc not in countries:
                countries.append(str(cc))
        for raf in a.get("raw_affiliation_strings") or []:
            if raf and raf not in raw_affs:
                raw_affs.append(str(raf))

    topics_all = [
        str(t.get("display_name"))
        for t in (raw.get("topics") or [])
        if isinstance(t, dict) and t.get("display_name")
    ]
    keywords_all = [
        str(k.get("display_name"))
        for k in (raw.get("keywords") or [])
        if isinstance(k, dict) and k.get("display_name")
    ]
    mesh_all = [
        str(m.get("descriptor_name"))
        for m in (raw.get("mesh") or [])
        if isinstance(m, dict) and m.get("descriptor_name")
    ]
    mesh_major = [
        str(m.get("descriptor_name"))
        for m in (raw.get("mesh") or [])
        if isinstance(m, dict) and m.get("is_major_topic") and m.get("descriptor_name")
    ]
    grants_funders = [
        str(g.get("funder_display_name"))
        for g in (raw.get("grants") or [])
        if isinstance(g, dict) and g.get("funder_display_name")
    ]
    grants_awards = [
        str(g.get("award_id"))
        for g in (raw.get("grants") or [])
        if isinstance(g, dict) and g.get("award_id")
    ]
    sdgs_all = [
        str(s.get("display_name"))
        for s in (raw.get("sustainable_development_goals") or [])
        if isinstance(s, dict) and s.get("display_name")
    ]
    counts_by_year_str = "; ".join(
        f"{c.get('year')}:{c.get('cited_by_count')}"
        for c in (raw.get("counts_by_year") or [])
        if isinstance(c, dict) and c.get("year") is not None
    )

    def _join_or_none(vals: list[str]) -> Optional[str]:
        return "; ".join(vals) if vals else None

    return {
        "openalex_id": raw.get("id"),
        "doi": raw.get("doi"),
        "pmid": ids.get("pmid"),
        "pmcid": ids.get("pmcid"),
        "mag_id": ids.get("mag"),
        "title": raw.get("title") or raw.get("display_name"),
        "publication_year": raw.get("publication_year"),
        "publication_date": raw.get("publication_date"),
        "type": raw.get("type"),
        "type_crossref": raw.get("type_crossref"),
        "language": raw.get("language"),
        "is_retracted": raw.get("is_retracted"),
        "is_paratext": raw.get("is_paratext"),
        "volume": biblio.get("volume"),
        "issue": biblio.get("issue"),
        "first_page": biblio.get("first_page"),
        "last_page": biblio.get("last_page"),
        "source_id": source.get("id"),
        "journal_name": source.get("display_name"),
        "issn_l": source.get("issn_l"),
        "issn_all": _join_or_none(list(source.get("issn") or [])),
        "source_type": source.get("type"),
        "publisher": source.get("host_organization_name"),
        "landing_page_url": primary_loc.get("landing_page_url"),
        "pdf_url": primary_loc.get("pdf_url"),
        "license": primary_loc.get("license"),
        "version": primary_loc.get("version"),
        "is_oa": oa.get("is_oa"),
        "oa_status": oa.get("oa_status"),
        "oa_url": oa.get("oa_url"),
        "any_repository_has_fulltext": oa.get("any_repository_has_fulltext"),
        "locations_count": raw.get("locations_count"),
        "authors_count": len(authorships),
        "authors_all": _join_or_none(author_names),
        "author_ids_all": _join_or_none(author_ids),
        "author_orcids_all": _join_or_none(author_orcids),
        "first_author": author_names[0] if author_names else None,
        "last_author": author_names[-1] if author_names else None,
        "corresponding_authors": _join_or_none(corr_authors),
        "corresponding_institutions": _join_or_none(corr_insts),
        "institutions_all": _join_or_none(inst_names),
        "institution_ids_all": _join_or_none(inst_ids),
        "institution_rors_all": _join_or_none(inst_rors),
        "countries_all": _join_or_none(countries),
        "raw_affiliations_all": _join_or_none(raw_affs),
        "cited_by_count": raw.get("cited_by_count"),
        "fwci": raw.get("fwci"),
        "citation_normalized_percentile": cnp.get("value") if isinstance(cnp, dict) else None,
        "is_in_top_1_percent": cnp.get("is_in_top_1_percent") if isinstance(cnp, dict) else None,
        "is_in_top_10_percent": cnp.get("is_in_top_10_percent") if isinstance(cnp, dict) else None,
        "cited_by_percentile_year_min": cbpy.get("min") if isinstance(cbpy, dict) else None,
        "cited_by_percentile_year_max": cbpy.get("max") if isinstance(cbpy, dict) else None,
        "referenced_works_count": raw.get("referenced_works_count"),
        "counts_by_year": counts_by_year_str or None,
        "primary_topic": pt.get("display_name"),
        "primary_subfield": pt_sub.get("display_name"),
        "primary_field": pt_fld.get("display_name"),
        "primary_domain": pt_dom.get("display_name"),
        "topics_all": _join_or_none(topics_all),
        "keywords_all": _join_or_none(keywords_all),
        "mesh_terms_all": _join_or_none(mesh_all),
        "mesh_major_topics": _join_or_none(mesh_major),
        "grants_funders": _join_or_none(grants_funders),
        "grants_award_ids": _join_or_none(grants_awards),
        "sdgs_all": _join_or_none(sdgs_all),
        "abstract_text": reconstruct_abstract(raw.get("abstract_inverted_index")),
    }


def flatten_openalex_works_full(raw_works: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Flatten a list of raw OpenAlex work dicts into full-column bibliographic records."""
    return [flatten_openalex_work_full(w) for w in raw_works if isinstance(w, dict) and w.get("id")]
