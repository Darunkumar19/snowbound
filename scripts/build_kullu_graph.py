"""Build snowbound_core/data/kullu_valley_graph.json from OpenStreetMap roads.

The graph is hand-picked (plan section 5: "hand-build it, no full GIS ingestion"): the
node list, which pairs of nodes are joined, and the population mapping are written out
below. The script only measures each chosen road on the real OpenStreetMap network:
it routes between the two end points and records the length and the OSM way ids.

Data sources
- Roads: OpenStreetMap contributors (ODbL 1.0), read from the Overture Maps Foundation
  transportation extract (release below), which republishes OSM roads under ODbL with
  the OSM way ids. It is on AWS Open Data (s3://overturemaps-us-west-2, anonymous read).
- Village and town points: OSM place nodes, same release (divisions theme).
- Populations: Census of India 2011 village totals, as listed by census2011.co.in for
  Manali and Kullu tehsils (read 18 Dec 2026). Not yet checked against the official
  Primary Census Abstract. A census "village" here is a revenue unit (muhal / phati),
  which can cover several hamlets, so the mapping to one map point is approximate.
- Health centres: NHM Himachal Pradesh delivery-point notification (10 Oct 2023) lists
  DH Kullu, CH Manali and a Kullu-block CHC that reads "Jan" in the scanned text, which
  we take to be CHC Jari (unconfirmed). Each centre is placed on its town's OSM point,
  not on the building.

Modelling assumptions (not facts)
- The Kullu-Manali highway (right bank) from Bhuntar to Manali is the always-open spine.
- clearTimeHours = 0.5 + 0.35 h per km of road. Not measured; a placeholder rate.
- Depots at Kullu and Manali and the five machines are assumed staging points.
- isCritical is set only where OSM maps a school building within about 0.5 km of the
  village point (Burwa, Malana). OSM school coverage here is sparse, so a village
  without the flag may still have a school.

Usage (needs network access to AWS S3 and: pip install pyarrow shapely networkx)
    python scripts/build_kullu_graph.py            # fetch, route, write outputs
    python scripts/build_kullu_graph.py --cache DIR  # keep the downloaded extract in DIR
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_GRAPH = ROOT / "snowbound_core" / "data" / "kullu_valley_graph.json"
OUT_SOURCES = ROOT / "snowbound_core" / "data" / "kullu_valley_sources.json"
OUT_GEOJSON = ROOT / "frontend" / "kullu_valley_roads.geojson"  # road shapes for the map only

OVERTURE_RELEASE = "2026-12-16.0"
OVERTURE_BUCKET = "overturemaps-us-west-2"
BBOX = (76.95, 31.80, 77.50, 32.40)  # W, S, E, N: Bhuntar to Solang, Parvati valley to Pulga

MOTORABLE = {"trunk", "primary", "secondary", "tertiary", "unclassified", "residential",
             "service", "living_street", "track", "unknown"}
CLASS_PENALTY = {"track": 1.6, "unknown": 1.3, "service": 1.2}
CLEAR_BASE_H = 0.5
CLEAR_PER_KM_H = 0.35

CENSUS_SOURCE = {
    "Manali": "https://www.census2011.co.in/data/subdistrict/117-manali-kullu-himachal-pradesh.html",
    "Kullu": "https://www.census2011.co.in/data/subdistrict/118-kullu-kullu-himachal-pradesh.html",
}

# id, display name, OSM place node, lat, lon (from that node), census tehsil, census name,
# census 2011 population, note. Population 0 = junction or not matched (modelling choice).
NODES = [
    # Spine (always open). Population 0: a spine node can never be cut off.
    ("N_BHUNTAR", "Bhuntar", "n342116240", None, None, None, None, 0, "spine junction; placed where the Manikaran road leaves the highway (computed), about 2.4 km north of the OSM Bhuntar town point"),
    ("N_KULLU", "Kullu", "n287468687", 31.9579, 77.1089, None, None, 0, "spine; DH/Regional Hospital Kullu placed here; depot (assumed)"),
    ("N_RAISON", "Raison", "n540680647", 32.0578, 77.1349, None, None, 0, "spine junction"),
    ("N_KATRAIN", "Katrain", "n2624689702", 32.1038, 77.1387, None, None, 0, "spine junction"),
    ("N_PATLIKUHAL", "Patlikuhal", "n848576378", 32.1177, 77.1473, None, None, 0, "spine junction"),
    ("N_MANALI", "Manali", "n245773022", 32.2455, 77.1873, None, None, 0, "spine; CH Manali placed here; depot (assumed)"),
    # Left bank (old Kullu-Manali road) and its side roads
    ("N_NAGGAR", "Naggar", "n861687418", 32.1132, 77.1640, "Kullu", "Nagar", 1556, ""),
    ("N_RUMSU", "Rumsu", "n1185954338", 32.1144, 77.1794, "Kullu", "Up Muhal Rumsu", 1010, ""),
    ("N_J_JANA_ROAD", "Jana road junction", None, None, None, None, None, 0, "junction where the left-bank road from Raison meets the Naggar-Jana road (computed)"),
    ("N_JANA", "Jana", "n8630756227", 32.0584, 77.1567, "Kullu", "Jana", 884, ""),
    ("N_HARIPUR", "Haripur", "n806252555", 32.1458, 77.1757, "Manali", "Up Muhal Haripur", 805, ""),
    ("N_PANGAN", "Pangan", "n848576347", 32.1574, 77.1605, "Manali", "Muhal Pangan", 602, "Kullu tehsil also lists 'Up Muhal Pangan' (586); which unit this point is in is unverified"),
    ("N_SAJLA", "Sajla", "n806252559", 32.1734, 77.1917, "Manali", "Sajla", 622, ""),
    ("N_JAGATSUKH", "Jagatsukh", "n786582302", 32.1998, 77.2019, "Manali", "Muhal Jagatsukh", 1719, ""),
    ("N_PRINI", "Prini", "n8630843714", 32.2222, 77.2023, "Manali", "Muhal Prini", 961, ""),
    ("N_ALEO", "Aleo", "n8630843713", 32.2284, 77.1978, "Manali", "Up Muhal Aleu", 1625, ""),
    ("N_HAMTA", "Hamta", "n8630843711", 32.2257, 77.2123, "Manali", "Up Muhal Hamta", 98, "sub-units 'Hamta 1/7' (59) and 'Hamta 2/17' (28) not added"),
    # North of Manali: Manali-Leh road (east) and Goshal-Shanag-Burwa road (west)
    ("N_J_VASHISHT", "Vashisht turn", None, None, None, None, None, 0, "junction where the Vashisht road leaves the Manali-Leh road (computed)"),
    ("N_VASHISHT", "Vashisht", "n2298138328", 32.2669, 77.1876, "Manali", "Bashisht", 1626, ""),
    ("N_BAHANG", "Bahang", "n864470967", 32.2756, 77.1811, "Manali", "Up Muhal Bahang", 1567, ""),
    ("N_GOSHAL", "Goshal", "n795847251", 32.2740, 77.1749, "Manali", "Up Muhal Gaushal", 823, ""),
    ("N_SHANAG", "Shanag", "n795826238", 32.2816, 77.1708, "Manali", "Up Muhal Shanag", 850, ""),
    ("N_BURWA", "Burwa", "n9775442965", 32.2940, 77.1707, "Manali", "Muhal Buruwa", 1294, "isCritical: OSM maps 'Government Middle School' (way 574622147) here"),
    ("N_PALCHAN", "Palchan", "n342116314", 32.3095, 77.1758, "Manali", "Palchan", 1241, ""),
    ("N_KOTHI", "Kothi", "n7628627073", 32.3144, 77.1857, "Manali", "UP Muhal Kothi", 349, ""),
    ("N_SOLANG", "Solang", "n402282690", 32.3161, 77.1566, "Manali", "UP Muhal Solang", 1016, ""),
    # Parvati valley
    ("N_SHAT", "Shat", "n540736196", 31.9717, 77.2149, "Kullu", "Shat", 1633, ""),
    ("N_JARI", "Jari", "n540716992", 31.9964, 77.2454, "Kullu", "Jari", 0, "CHC Jari placed here (hospital, so never cut off); census population 2,725 not counted"),
    ("N_J_MALANA", "Malana road turn", None, None, None, None, None, 0, "junction where the Malana road leaves the Manikaran road (computed)"),
    ("N_MALANA", "Malana", "n756382662", 32.0618, 77.2600, "Kullu", "Malana", 1722, "village point is about 1 km from the road end; isCritical: OSM maps a school building here (way 402025806)"),
    ("N_KASOL", "Kasol", "n756382658", 32.0104, 77.3166, None, None, 0, "no matching census village found; treated as a junction"),
    ("N_MANIKARAN", "Manikaran", "n4397107911", 32.0273, 77.3464, "Kullu", "Manikarn", 6136, "census unit is a large revenue unit; population of the point itself is smaller"),
    ("N_PULGA", "Pulga", "n245772916", 31.9952, 77.4403, "Kullu", "Up Muhal Pulag", 208, ""),
    # Short side roads off the spine
    ("N_KHOKHAN", "Khokhan", "n10669142773", 31.8800, 77.1330, "Kullu", "Khokhan", 3193, ""),
    ("N_PEEJ", "Peej", "n6665742450", 31.9443, 77.1004, "Kullu", "Peej", 3114, ""),
    ("N_FOJAL", "Fojal", "n8632200980", 32.0957, 77.0885, "Kullu", "Fojal", 492, ""),
]
HOSPITALS = {"N_KULLU": "DH/Regional Hospital Kullu", "N_MANALI": "CH Manali", "N_JARI": "CHC Jari (unconfirmed reading)"}
DEPOTS = {"N_KULLU", "N_MANALI"}
# Link roads that run along the Manali-Leh highway: route them on the trunk road, not on
# parallel village lanes (which would make two graph edges share one physical road).
PREFER_TRUNK = {"E_MANALI_JVASHISHT", "E_JVASHISHT_BAHANG", "E_BAHANG_PALCHAN", "E_PALCHAN_KOTHI", "E_PALCHAN_SOLANG"}
CRITICAL = {"N_BURWA", "N_MALANA"}

# id, u, v, name, aliases, is_spine, allow_trunk
EDGES = [
    ("E_SPINE_BHUNTAR_KULLU", "N_BHUNTAR", "N_KULLU", "Kullu-Manali highway (Bhuntar-Kullu)", [], True, True),
    ("E_SPINE_KULLU_RAISON", "N_KULLU", "N_RAISON", "Kullu-Manali highway (Kullu-Raison)", [], True, True),
    ("E_SPINE_RAISON_KATRAIN", "N_RAISON", "N_KATRAIN", "Kullu-Manali highway (Raison-Katrain)", [], True, True),
    ("E_SPINE_KATRAIN_PATLIKUHAL", "N_KATRAIN", "N_PATLIKUHAL", "Kullu-Manali highway (Katrain-Patlikuhal)", [], True, True),
    ("E_SPINE_PATLIKUHAL_MANALI", "N_PATLIKUHAL", "N_MANALI", "Kullu-Manali highway (Patlikuhal-Manali)", [], True, True),
    ("E_BRIDGE_NAGGAR", "N_PATLIKUHAL", "N_NAGGAR", "Naggar link road", ["Naggar road", "Patlikuhal Naggar road", "नग्गर लिंक रोड", "नग्गर रोड", "नगर लिंक रोड", "नगर रोड"], False, False),
    ("E_NAGGAR_RUMSU", "N_NAGGAR", "N_RUMSU", "Naggar-Rumsu road", ["Rumsu road", "रुमसू रोड"], False, False),
    ("E_NAGGAR_JANAROAD", "N_NAGGAR", "N_J_JANA_ROAD", "Naggar-Jana road (lower part)", ["Jana road", "जाणा रोड"], False, False),
    ("E_RAISON_JANAROAD", "N_RAISON", "N_J_JANA_ROAD", "Raison left-bank road", ["Raison pul road", "left bank road", "रायसन पुल रोड"], False, True),
    ("E_JANAROAD_JANA", "N_J_JANA_ROAD", "N_JANA", "Naggar-Jana road (upper part)", ["Jana upper road", "जाणा ऊपर वाली रोड"], False, False),
    ("E_NAGGAR_HARIPUR", "N_NAGGAR", "N_HARIPUR", "Old Kullu-Manali road (Naggar-Haripur)", ["Haripur road", "हरिपुर रोड"], False, False),
    ("E_PATLIKUHAL_PANGAN", "N_PATLIKUHAL", "N_PANGAN", "Patlikuhal-Pangan road", ["Pangan road", "पंगाण रोड"], False, True),
    ("E_HARIPUR_SAJLA", "N_HARIPUR", "N_SAJLA", "Old Kullu-Manali road (Haripur-Sajla)", ["Sajla road", "सजला रोड"], False, False),
    ("E_SAJLA_JAGATSUKH", "N_SAJLA", "N_JAGATSUKH", "Old Kullu-Manali road (Sajla-Jagatsukh)", ["Jagatsukh road", "जगतसुख रोड"], False, False),
    ("E_JAGATSUKH_PRINI", "N_JAGATSUKH", "N_PRINI", "Old Kullu-Manali road (Jagatsukh-Prini)", ["Prini road", "प्रीणी रोड"], False, False),
    ("E_PRINI_ALEO", "N_PRINI", "N_ALEO", "Old Kullu-Manali road (Prini-Aleo)", ["Aleo road", "आलेओ रोड"], False, False),
    ("E_PRINI_HAMTA", "N_PRINI", "N_HAMTA", "Prini-Hamta road", ["Hamta road", "हामटा रोड"], False, False),
    ("E_ALEO_MANALI", "N_ALEO", "N_MANALI", "Aleo-Manali bridge road", ["Aleo pul", "आलेओ पुल"], False, True),
    ("E_MANALI_JVASHISHT", "N_MANALI", "N_J_VASHISHT", "Manali-Leh road (Manali-Vashisht turn)", ["Manali Leh road", "Beas bridge road", "मनाली लेह रोड"], False, True),
    ("E_JVASHISHT_VASHISHT", "N_J_VASHISHT", "N_VASHISHT", "Vashisht road", ["Vashisht road", "वशिष्ठ रोड"], False, True),
    ("E_JVASHISHT_BAHANG", "N_J_VASHISHT", "N_BAHANG", "Manali-Leh road (Vashisht turn-Bahang)", ["Bahang road", "बाहंग रोड"], False, True),
    ("E_BAHANG_PALCHAN", "N_BAHANG", "N_PALCHAN", "Manali-Leh road (Bahang-Palchan)", ["Palchan road", "पलचान रोड"], False, True),
    ("E_MANALI_GOSHAL", "N_MANALI", "N_GOSHAL", "Goshal road", ["Goshal road", "गोशाल रोड"], False, False),
    ("E_GOSHAL_SHANAG", "N_GOSHAL", "N_SHANAG", "Goshal-Shanag road", ["Shanag road", "शनाग रोड"], False, False),
    ("E_SHANAG_BURWA", "N_SHANAG", "N_BURWA", "Shanag-Burwa road", ["Burwa road", "बुरुआ रोड"], False, False),
    ("E_BURWA_PALCHAN", "N_BURWA", "N_PALCHAN", "Burwa-Palchan road", ["Burwa Palchan road", "बुरुआ पलचान रोड"], False, True),
    ("E_PALCHAN_KOTHI", "N_PALCHAN", "N_KOTHI", "Palchan-Kothi road", ["Kothi road", "कोठी रोड"], False, True),
    ("E_PALCHAN_SOLANG", "N_PALCHAN", "N_SOLANG", "Solang road", ["Solang road", "सोलंग रोड"], False, True),
    ("E_BHUNTAR_SHAT", "N_BHUNTAR", "N_SHAT", "Bhuntar-Manikaran road (Bhuntar-Shat)", ["Manikaran road", "Shat road", "मणिकर्ण रोड"], False, True),
    ("E_SHAT_JARI", "N_SHAT", "N_JARI", "Bhuntar-Manikaran road (Shat-Jari)", ["Jari road", "जरी रोड"], False, False),
    ("E_JARI_JMALANA", "N_JARI", "N_J_MALANA", "Bhuntar-Manikaran road (Jari-Malana turn)", ["Jari Kasol road", "जरी कसोल रोड"], False, False),
    ("E_JMALANA_MALANA", "N_J_MALANA", "N_MALANA", "Malana road", ["Malana road", "मलाणा रोड"], False, False),
    ("E_JMALANA_KASOL", "N_J_MALANA", "N_KASOL", "Bhuntar-Manikaran road (Malana turn-Kasol)", ["Kasol road", "कसोल रोड"], False, False),
    ("E_KASOL_MANIKARAN", "N_KASOL", "N_MANIKARAN", "Bhuntar-Manikaran road (Kasol-Manikaran)", ["Manikaran road upper", "मणिकर्ण कसोल रोड"], False, False),
    ("E_MANIKARAN_PULGA", "N_MANIKARAN", "N_PULGA", "Manikaran-Barshaini road", ["Pulga road", "Barshaini road", "पुलगा रोड"], False, False),
    ("E_BHUNTAR_KHOKHAN", "N_BHUNTAR", "N_KHOKHAN", "Khokhan road", ["Khokhan road", "खोखन रोड"], False, True),
    ("E_KULLU_PEEJ", "N_KULLU", "N_PEEJ", "Kullu-Peej road", ["Peej road", "पीज रोड"], False, False),
    ("E_KATRAIN_FOJAL", "N_KATRAIN", "N_FOJAL", "Phojal road", ["Fojal road", "Phojal road", "फोजल रोड"], False, False),
]

MACHINES = [
    {"id": "DOZER-01", "aliases": ["dozer", "डोज़र"], "type": "DOZER", "startNode": "N_KULLU", "speedKmh": 12},
    {"id": "JCB-01", "aliases": ["JCB 1", "जेसीबी एक"], "type": "JCB", "startNode": "N_KULLU", "speedKmh": 20},
    {"id": "JCB-02", "aliases": ["JCB 2", "जेसीबी दो"], "type": "JCB", "startNode": "N_KULLU", "speedKmh": 20},
    {"id": "JCB-03", "aliases": ["JCB 3", "जेसीबी तीन"], "type": "JCB", "startNode": "N_MANALI", "speedKmh": 20},
    {"id": "JCB-05", "aliases": ["JCB 5", "जेसीबी पांच"], "type": "JCB", "startNode": "N_MANALI", "speedKmh": 20},
]

NOTE = (
    "Roads: OpenStreetMap road segments (ODbL), measured on the OSM network; which agency "
    "maintains each road is not verified. Populations: Census 2011 village totals mapped to "
    "OSM place points by name; approximate. Junction population 0 is a modelling assumption. "
    "Health centres sit on their town's point. isCritical marks only villages where OSM maps "
    "a school; approximate. clearTimeHours, depots and machines are modelling assumptions. "
    "Storm closures are simulated. Devanagari aliases need a native-speaker check. Per-node "
    "sources: kullu_valley_sources.json."
)


def hav_km(a, b) -> float:
    """Great-circle distance in km between (lon, lat) points."""
    lo1, la1, lo2, la2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(h))


def fetch_segments(cache: Path):
    import pyarrow.compute as pc
    import pyarrow.dataset as ds
    import pyarrow.fs as pafs
    import pyarrow.parquet as pq

    path = cache / f"overture-{OVERTURE_RELEASE}-segments.parquet"
    if not path.exists():
        s3 = pafs.S3FileSystem(anonymous=True, region="us-west-2")
        data = ds.dataset(f"{OVERTURE_BUCKET}/release/{OVERTURE_RELEASE}/theme=transportation/type=segment",
                          filesystem=s3, format="parquet")
        w, s, e, n = BBOX
        flt = (pc.field("bbox", "xmin") < e) & (pc.field("bbox", "xmax") > w) & \
              (pc.field("bbox", "ymin") < n) & (pc.field("bbox", "ymax") > s)
        cache.mkdir(parents=True, exist_ok=True)
        pq.write_table(data.to_table(filter=flt), path)
    return pq.read_table(path).to_pandas()


def build_network(segments):
    import networkx as nx
    import shapely
    from shapely.ops import substring

    G = nx.Graph()
    pos = {}
    for _, r in segments.iterrows():
        if r["subtype"] != "road" or r["class"] not in MOTORABLE:
            continue
        geom = shapely.from_wkb(r["geometry"])
        name = r["names"]["primary"] if r["names"] is not None else None
        osm = [(x["record_id"].split("@")[0], tuple(x["between"]) if x["between"] is not None else (0.0, 1.0))
               for x in r["sources"] if x["dataset"] == "OpenStreetMap"]
        conns = sorted(r["connectors"], key=lambda c: c["at"])
        for a, b in zip(conns, conns[1:]):
            if b["at"] <= a["at"]:
                continue
            coords = list(substring(geom, a["at"], b["at"], normalized=True).coords)
            length = sum(hav_km(coords[i], coords[i + 1]) for i in range(len(coords) - 1))
            if length <= 0:
                continue
            ways = sorted({int(w[1:]) for w, (x0, x1) in osm if w.startswith("w") and x0 <= b["at"] and x1 >= a["at"]})
            u, v = a["connector_id"], b["connector_id"]
            pos[u], pos[v] = coords[0], coords[-1]
            if G.has_edge(u, v) and G[u][v]["len"] <= length:
                continue
            pen = CLASS_PENALTY.get(r["class"], 1.0)
            G.add_edge(u, v, len=length, w=length * pen, w_spine=length * (1.0 if r["class"] == "trunk" else 2.0),
                       cls=r["class"], name=name, ways=ways, coords=coords)
    biggest = max(nx.connected_components(G), key=len)
    return G.subgraph(biggest).copy(), pos


def main() -> int:
    import networkx as nx

    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=str(ROOT / ".cache" / "osm"))
    args = ap.parse_args()

    G, pos = build_network(fetch_segments(Path(args.cache)))
    no_trunk = G.copy()
    no_trunk.remove_edges_from([(u, v) for u, v, a in G.edges(data=True) if a["cls"] == "trunk"])

    def snap(lat, lon):
        best = min(G.nodes, key=lambda c: (pos[c][0] - lon) ** 2 + (pos[c][1] - lat) ** 2)
        return best, hav_km(pos[best], (lon, lat))

    snapped, snap_m = {}, {}
    for nid, _name, _osm, lat, lon, *_ in NODES:
        if lat is not None:
            snapped[nid], d = snap(lat, lon)
            snap_m[nid] = round(d * 1000)

    def route(u, v, allow_trunk, spine):
        H = G if allow_trunk else no_trunk
        weight = "w_spine" if spine else "w"
        return nx.shortest_path(H, snapped[u], snapped[v], weight=weight), H

    # Computed junctions: where the road from ``root`` towards t1 and towards t2 splits.
    # A target is a node id or a (lat, lon) point. Each entry: (root, t1, t2, prefer_trunk).
    junctions = {
        "N_BHUNTAR": ("N_SHAT", "N_KULLU", (31.8875, 77.1436), True),  # OSM Bhuntar town point
        "N_J_JANA_ROAD": ("N_JANA", "N_NAGGAR", "N_RAISON", False),
        "N_J_MALANA": ("N_JARI", "N_MALANA", "N_KASOL", False),
        "N_J_VASHISHT": ("N_MANALI", "N_VASHISHT", "N_BAHANG", True),
    }

    def conn(ref):
        return snapped[ref] if isinstance(ref, str) else snap(*ref)[0]

    for nid, (root, t1, t2, trunk) in junctions.items():
        w = "w_spine" if trunk else "w"
        p1 = nx.shortest_path(G, conn(root), conn(t1), weight=w)
        p2 = nx.shortest_path(G, conn(root), conn(t2), weight=w)
        i = 0
        while i < min(len(p1), len(p2)) and p1[i] == p2[i]:
            i += 1
        snapped[nid] = p1[i - 1]
        snap_m[nid] = 0

    node_out, sources_nodes = [], []
    for nid, name, osm, lat, lon, tehsil, cname, popn, note in NODES:
        if lat is None:
            lon, lat = pos[snapped[nid]]
        node_out.append({
            "id": nid, "name": name, "lat": round(lat, 5), "lon": round(lon, 5), "population": popn,
            "isHospital": nid in HOSPITALS, "isCritical": nid in CRITICAL, "isDepot": nid in DEPOTS,
            "isSpine": any(e[5] and nid in (e[1], e[2]) for e in EDGES),
        })
        sources_nodes.append({
            "id": nid, "osmPlaceNode": osm, "censusTehsil": tehsil, "censusName": cname,
            "censusSource": CENSUS_SOURCE.get(tehsil), "healthCentre": HOSPITALS.get(nid),
            "snapToRoadM": snap_m[nid], "note": note,
        })

    edge_out, features, sources_edges = [], [], []
    used: dict = {}
    for eid, u, v, name, aliases, spine, allow_trunk in EDGES:
        path, H = route(u, v, allow_trunk, spine or eid in PREFER_TRUNK)
        for a, b in zip(path, path[1:]):
            used.setdefault(frozenset((a, b)), []).append(eid)
        pieces = [H[a][b] for a, b in zip(path, path[1:])]
        length = sum(p["len"] for p in pieces)
        ways = sorted({w for p in pieces for w in p["ways"]})
        coords = []
        for a, b in zip(path, path[1:]):
            cs = H[a][b]["coords"]
            if hav_km(cs[0], pos[a]) > hav_km(cs[-1], pos[a]):
                cs = cs[::-1]
            coords.extend(cs if not coords else cs[1:])
        osm_names = sorted({p["name"] for p in pieces if p["name"]})
        length_km = round(length, 2)
        edge_out.append({
            "id": eid, "u": u, "v": v, "name": name, "aliases": aliases, "lengthKm": length_km,
            "clearTimeHours": 0.5 if spine else round(CLEAR_BASE_H + CLEAR_PER_KM_H * length, 2),
            "isSpine": spine, "osmWayIds": ways,
        })
        sources_edges.append({"id": eid, "osmNames": osm_names,
                              "osmClasses": sorted({p["cls"] for p in pieces}), "lengthKm": length_km})
        features.append({"type": "Feature", "properties": {"id": eid, "name": name, "isSpine": spine},
                         "geometry": {"type": "LineString", "coordinates": [[round(x, 5), round(y, 5)] for x, y in coords]}})

    shared = {}
    for piece, eids in used.items():
        if len(eids) > 1:
            key = tuple(sorted(eids))
            shared[key] = shared.get(key, 0) + G.edges[tuple(piece)]["len"]
    for key, km in sorted(shared.items()):
        print(f"WARNING: {' and '.join(key)} share {km:.2f} km of road")

    graph = {"version": 2, "placeholder": False, "note": NOTE,
             "nodes": node_out, "edges": edge_out, "machines": MACHINES}
    sources = {
        "attribution": [
            "Road geometry and lengths: (c) OpenStreetMap contributors, ODbL 1.0, via Overture Maps "
            f"Foundation release {OVERTURE_RELEASE} (AWS Open Data, s3://{OVERTURE_BUCKET}).",
            "Populations: Census of India 2011 village totals, as listed by census2011.co.in "
            "(read 18 Dec 2026), not yet checked against the official Primary Census Abstract.",
            "Health centres: NHM Himachal Pradesh delivery points notification, 10 Oct 2023 "
            "(https://nhm.hp.gov.in/storage/app/media/uploaded-files/revised-notification-of-delivery-points-10102023-1.pdf).",
        ],
        "assumptions": {
            "clearTimeHours": f"{CLEAR_BASE_H} + {CLEAR_PER_KM_H} h per km for link roads; 0.5 for spine (never closes)",
            "spine": "Kullu-Manali highway, Bhuntar to Manali, always open",
            "depots": "Kullu and Manali, assumed staging points",
            "isCritical": "only villages with an OSM-mapped school building nearby",
            "overlaps": "a few edges share under 0.6 km of road where a village point sits a little off "
                        "the junction; the build script prints them",
        },
        "nodes": sources_nodes,
        "edges": sources_edges,
    }
    for path, obj in ((OUT_GRAPH, graph), (OUT_SOURCES, sources),
                      (OUT_GEOJSON, {"type": "FeatureCollection", "features": features})):
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(obj, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
    print(f"{len(node_out)} nodes, {len(edge_out)} edges, "
          f"{sum(n['population'] for n in node_out)} people in villages")
    for e in edge_out:
        print(f"  {e['id']:28s} {e['lengthKm']:6.2f} km  clear {e['clearTimeHours']:4.2f} h  ways {len(e['osmWayIds'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
