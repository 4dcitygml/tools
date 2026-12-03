# Copyright (c) 2026 4dcitygml
# SPDX-License-Identifier: Apache-2.0
"""The CityGML the tests write, built in one place.

    city_model(building("gml-1", building_id="13101-bldg-1", city="13101", storeys=3,
                        lod0=SQUARE, lod2=box_faces(SQUARE, 10.0)))

CityGML 2.0 with prefixed elements (core:CityModel) by default; version="1.0" writes the 1.0 variant
in the default namespace, as the 1.0 cities' files are. Points are (lat, lon, z), the axis order of
EPSG:6697 and of the files the tools read. The parts nest: a ring in a polygon, polygons in a
surface or a solid, the geometry and the attributes in a building, buildings in a city model.
"""
from __future__ import annotations

import base64

NAMESPACES = {
    "2.0": {
        "core": "http://www.opengis.net/citygml/2.0",
        "bldg": "http://www.opengis.net/citygml/building/2.0",
        "gen": "http://www.opengis.net/citygml/generics/2.0",
        "app": "http://www.opengis.net/citygml/appearance/2.0",
        "gml": "http://www.opengis.net/gml",
        "uro": "https://www.geospatial.jp/iur/uro/3.2",
    },
    "1.0": {
        "": "http://www.opengis.net/citygml/1.0",
        "bldg": "http://www.opengis.net/citygml/building/1.0",
        "gen": "http://www.opengis.net/citygml/generics/1.0",
        "app": "http://www.opengis.net/citygml/appearance/1.0",
        "gml": "http://www.opengis.net/gml",
    },
}

# A PLATEAU city's 4dcitygml.json: its building ID is uro:buildingID (an undeclared city has no dialect,
# its building ID is gml:id and the i-UR features are off).
PLATEAU_CITY = {"repo": "o/r", "building_id": {"type": "uro:buildingID"}, "dialect": "plateau", "crs": "EPSG:6697"}

# A footprint of about 100 m (latitude 35.68, longitude 139.765), counter-clockwise, at height 0.
SQUARE = [(35.680, 139.765, 0.0), (35.680, 139.766, 0.0), (35.681, 139.766, 0.0), (35.681, 139.765, 0.0)]

# The smallest PNG: one pixel.
PNG_1PX = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGBgAAAABQABh6FO1AAAAABJRU5ErkJggg==")


def _core(version: str) -> str:
    return "" if version == "1.0" else "core:"


def header(version: str = "2.0") -> str:
    """The opening CityModel tag with the namespaces of `version`."""
    names = " ".join(f'xmlns{":" + p if p else ""}="{uri}"' for p, uri in NAMESPACES[version].items())
    return f"<{_core(version)}CityModel {names}>"


def city_model(*members: str, version: str = "2.0") -> str:
    """A whole file: the header, each member (a building() or any city object) and the closing tag. 1.0 puts
    each member on a line of its own."""
    if version == "1.0":
        return header(version) + "\n" + "".join(m + "\n" for m in members) + "</CityModel>\n"
    return header(version) + "".join(members) + "</core:CityModel>"


def pos_list(points) -> str:
    """The posList of a closed ring: the first point repeated at the end."""
    return " ".join(f"{a} {b} {c}" for a, b, c in [*points, points[0]])


def ring(points, gml_id: "str | None" = None) -> str:
    attr = f' gml:id="{gml_id}"' if gml_id else ""
    return f"<gml:LinearRing{attr}><gml:posList>{pos_list(points)}</gml:posList></gml:LinearRing>"


def polygon(points, gml_id: "str | None" = None, ring_id: "str | None" = None) -> str:
    attr = f' gml:id="{gml_id}"' if gml_id else ""
    return f"<gml:Polygon{attr}><gml:exterior>{ring(points, ring_id)}</gml:exterior></gml:Polygon>"


def multi_surface(*polygons: str) -> str:
    return "<gml:MultiSurface>" + "".join(f"<gml:surfaceMember>{p}</gml:surfaceMember>" for p in polygons) + "</gml:MultiSurface>"


def box_faces(footprint, height: float) -> list:
    """The faces of a prism over `footprint` as (kind, points): the ground, a wall per edge, the roof."""
    top = [(a, b, height) for a, b, _ in footprint]
    walls = [("WallSurface", [p, q, (q[0], q[1], height), (p[0], p[1], height)])
             for p, q in zip(footprint, footprint[1:] + footprint[:1])]
    return [("GroundSurface", list(reversed(footprint))), *walls, ("RoofSurface", top)]


def building(gml_id: str, *, building_id: "str | None" = None, city: "str | None" = None, generic: "dict | None" = None,
             height: "float | str | None" = None, storeys: "int | str | None" = None, lod0=None, lod1=None, lod2=None,
             appearance: "str | None" = None, version: str = "2.0") -> str:
    """One city object member holding a bldg:Building.

    building_id / city: PLATEAU's uro:buildingIDAttribute; generic: {name: value} string attributes (gen:);
    height / storeys: measuredHeight / storeysAboveGround; lod0: footprint points; lod1: a prism's faces as
    box_faces gives them, written as one solid; lod2: such faces, each a boundary surface (a face's polygon id
    is "<gml_id>-<i>", its ring's "<gml_id>-<i>-r", for an appearance to name); appearance: an app:appearance
    element (texture())."""
    parts = [f'<bldg:Building gml:id="{gml_id}">']
    if appearance:
        parts.append(appearance)
    parts += [f'<gen:stringAttribute name="{k}"><gen:value>{v}</gen:value></gen:stringAttribute>'
              for k, v in (generic or {}).items()]
    if height is not None:
        parts.append(f'<bldg:measuredHeight uom="m">{height}</bldg:measuredHeight>')
    if storeys is not None:
        parts.append(f"<bldg:storeysAboveGround>{storeys}</bldg:storeysAboveGround>")
    if lod0 is not None:
        parts.append(f"<bldg:lod0FootPrint>{multi_surface(polygon(lod0))}</bldg:lod0FootPrint>")
    if lod1 is not None:
        shell = "".join(f"<gml:surfaceMember>{polygon(points)}</gml:surfaceMember>" for _, points in lod1)
        parts.append(f"<bldg:lod1Solid><gml:Solid><gml:exterior><gml:CompositeSurface>{shell}"
                     "</gml:CompositeSurface></gml:exterior></gml:Solid></bldg:lod1Solid>")
    for i, (kind, points) in enumerate(lod2 or []):
        face = polygon(points, f"{gml_id}-{i}", f"{gml_id}-{i}-r")
        parts.append(f"<bldg:boundedBy><bldg:{kind}><bldg:lod2MultiSurface>{multi_surface(face)}"
                     f"</bldg:lod2MultiSurface></bldg:{kind}></bldg:boundedBy>")
    if building_id is not None or city is not None:
        parts.append("<uro:buildingIDAttribute><uro:BuildingIDAttribute>"
                     + (f"<uro:buildingID>{building_id}</uro:buildingID>" if building_id is not None else "")
                     + (f"<uro:city>{city}</uro:city>" if city is not None else "")
                     + "</uro:BuildingIDAttribute></uro:buildingIDAttribute>")
    parts.append("</bldg:Building>")
    core = _core(version)
    return f"<{core}cityObjectMember>" + "".join(parts) + f"</{core}cityObjectMember>"


def texture(image: str, targets: dict) -> str:
    """An app:appearance with one ParameterizedTexture of `image`, mapped onto each target face:
    {polygon id: [(u, v), ...]}, the face's ring being "<polygon id>-r" (as building() names them)."""
    coords = "".join(f'<app:target uri="#{face}"><app:TexCoordList><app:textureCoordinates ring="#{face}-r">'
                     + " ".join(f"{u} {v}" for u, v in uvs)
                     + "</app:textureCoordinates></app:TexCoordList></app:target>" for face, uvs in targets.items())
    return ("<app:appearance><app:Appearance><app:theme>rgbTexture</app:theme><app:surfaceDataMember>"
            f"<app:ParameterizedTexture><app:imageURI>{image}</app:imageURI>{coords}"
            "</app:ParameterizedTexture></app:surfaceDataMember></app:Appearance></app:appearance>")


def plateau_tile(members, gml_ids=None) -> str:
    """A PLATEAU tile of buildings given as (buildingID, municipality, storeys); each gml:id is "gml-<buildingID>",
    or the one in `gml_ids` at the same place (an identity commit changes the buildingID only)."""
    return city_model(*(building(gml_ids[i] if gml_ids else f"gml-{stable}", building_id=stable, city=municipality,
                                 storeys=storeys) for i, (stable, municipality, storeys) in enumerate(members)))
