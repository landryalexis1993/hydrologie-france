
import json
import requests
from datetime import datetime, timezone

API = "https://hubeau.eaufrance.fr/api/v2/hydrometrie"
URL_STATIONS = f"{API}/referentiel/stations"

def recuperer_stations():
    stations = []
    url = URL_STATIONS
    params = {
        "format": "json",
        "size": 10000,
        "en_service": 1
    }

    while url:
        print("Téléchargement des stations...")
        response = requests.get(url, params=params, timeout=60)
        response.raise_for_status()
        resultat = response.json()

        stations.extend(resultat.get("data", []))
        url = resultat.get("next")
        params = None

    return stations

def creer_geojson(stations):
    features = []

    for station in stations:
        longitude = station.get("longitude_station")
        latitude = station.get("latitude_station")

        if longitude is None or latitude is None:
            continue

        properties = {
            "code_station": station.get("code_station"),
            "code_site": station.get("code_site"),
            "nom": station.get("libelle_station"),
            "cours_eau": station.get("libelle_cours_eau"),
            "commune": station.get("libelle_commune"),
            "debit": None,
            "hauteur": None,
            "classe_debit": "gris"
        }

        features.append({
            "type": "Feature",
            "geometry": {
                "type": "Point",
                "coordinates": [longitude, latitude]
            },
            "properties": properties
        })

    return {
        "type": "FeatureCollection",
        "name": "Hydrologie France",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "features": features
    }

def main():
    stations = recuperer_stations()
    geojson = creer_geojson(stations)

    with open("stations_hydrologie.geojson", "w", encoding="utf-8") as fichier:
        json.dump(geojson, fichier, ensure_ascii=False)

    print(f"Stations récupérées : {len(stations)}")
    print(f"Points GeoJSON créés : {len(geojson['features'])}")

if __name__ == "__main__":
    main()
