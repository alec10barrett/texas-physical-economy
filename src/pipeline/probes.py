"""Cheap upstream fingerprints: a header or a count, never the data itself.

A probe returns a small dict. The runner rebuilds when it differs from the
last good build's. Probes may raise; the runner treats that as 'unknown'
(it then falls back on the source's maximum age).
"""

import requests

UA = {"User-Agent": "texas-land-check-pipeline"}


def http_head(url, timeout=30):
    """ETag, Last-Modified and size of a downloadable file."""
    response = requests.head(url, headers=UA, timeout=timeout,
                             allow_redirects=True)
    response.raise_for_status()
    h = response.headers
    return {"etag": h.get("ETag"), "last_modified": h.get("Last-Modified"),
            "length": h.get("Content-Length")}


def arcgis_layer(layer_url, id_field="OBJECTID", timeout=60):
    """Feature count and highest id of an ArcGIS layer, plus the service's
    last edit date when it reports one."""
    def query(extra):
        response = requests.post(f"{layer_url}/query", data={
            "where": "1=1", "f": "json", **extra}, headers=UA,
            timeout=timeout)
        response.raise_for_status()
        data = response.json()
        if "error" in data:
            raise RuntimeError(str(data["error"])[:200])
        return data
    count = query({"returnCountOnly": "true"})["count"]
    stat = query({"outStatistics": (
        '[{"statisticType":"max","onStatisticField":"%s",'
        '"outStatisticFieldName":"m"}]' % id_field)})
    top = stat["features"][0]["attributes"]["m"]
    meta = requests.get(layer_url, params={"f": "json"}, headers=UA,
                        timeout=timeout).json()
    edited = (meta.get("editingInfo") or {}).get("dataLastEditDate")
    return {"count": count, "max_id": top, "last_edit": edited}


def socrata(view_id, domain="data.texas.gov", timeout=30):
    """When a Socrata dataset's rows last changed."""
    response = requests.get(f"https://{domain}/api/views/{view_id}.json",
                            headers=UA, timeout=timeout)
    response.raise_for_status()
    data = response.json()
    return {"rows_updated_at": data.get("rowsUpdatedAt"),
            "view_last_modified": data.get("viewLastModified")}
