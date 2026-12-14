from wording import link_urls


def test_bare_domains_and_full_urls_become_markdown_links():
    assert link_urls("Call 512-756-8291 · www.burnet-cad.org") == (
        "Call 512-756-8291 · [www.burnet-cad.org](https://www.burnet-cad.org)")
    assert link_urls("see msc.fema.gov.") == (
        "see [msc.fema.gov](https://msc.fema.gov).")
    assert link_urls("http://www.centraltexasgcd.org") == (
        "[http://www.centraltexasgcd.org](http://www.centraltexasgcd.org)")
    assert link_urls("ecos.fws.gov/ecp/species/33)") .startswith(
        "[ecos.fws.gov/ecp/species/33](https://ecos.fws.gov/ecp/species/33)")


def test_emails_and_ordinary_words_are_left_alone():
    assert link_urls("sodek@centraltexasgcd.org") == "sodek@centraltexasgcd.org"
    for text in ("Tex. Loc. Gov't Code 42.101", "Inc. and Co. e.g. this",
                 "about 0.1 mi outside", "Texas A&M Forest Service", ""):
        assert link_urls(text) == text


def test_html_links_open_in_a_new_tab():
    out = link_urls("Check broadbandmap.fcc.gov.", html=True)
    assert out == ('Check <a href="https://broadbandmap.fcc.gov" '
                   'target="_blank" rel="noopener noreferrer">'
                   'broadbandmap.fcc.gov</a>.')


def test_link_does_not_nest_inside_an_existing_link():
    once = link_urls("Visit www.example.org today")
    assert link_urls(once) == once


def test_card_text_links_websites():
    import land_check
    out = land_check._md_inline("Check **broadbandmap.fcc.gov** or email a@b.org")
    assert 'href="https://broadbandmap.fcc.gov"' in out
    assert "a@b.org" in out and 'href="https://b.org"' not in out
