
import json
import requests
from datetime import datetime, timezone, timedelta

API = "https://hubeau.eaufrance.fr/api/v2/hydrometrie"
URL_STATIONS = f"{API}/referentiel/stations"
URL_OBSERVATIONS = f"{API}/observations_tr"

DELAI_HEURES = 72
TAILLE_PAGE = 20000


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
        response = requests.get(url, params=params, timeout=120)
        response.raise_for_status()
        resultat = response.json()

        stations.extend(resultat.get("data", []))
        url = resultat.get("next")
        params = None

    return stations


def recuperer_observations():
    observations = {}

    date_limite = datetime.now(timezone.utc) - timedelta(hours=DELAI_HEURES)

    params = {
        "date_debut_obs": date_limite.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "grandeur_hydro": "Q,H",
        "sort": "desc",
        "size": TAILLE_PAGE
    }

    url = URL_OBSERVATIONS
    total = 0

    while url:
        print(f"Téléchargement des observations... {total} reçues")

        response = requests.get(url, params=params, timeout=120)
        response.raise_for_status()
        resultat = response.json()

        for obs in resultat.get("data", []):
            code = obs.get("code_station")
            grandeur = obs.get("grandeur_hydro")

            if not code or grandeur not in ("Q", "H"):
                continue

            date_obs = obs.get("date_obs")
            valeur = obs.get("resultat_obs")

            if date_obs is None or valeur is None:
                continue

            if code not in observations:
                observations[code] = {}

            # Le tri décroissant permet de conserver
            # la première observation rencontrée.
            if grandeur not in observations[code]:
                observations[code][grandeur] = {
                    "date": date_obs,
                    "valeur": valeur
                }

        total += len(resultat.get("data", []))
        url = resultat.get("next")
        params = None

    print(f"Observations téléchargées : {total}")
    print(f"Stations avec observations : {len(observations)}")

    return observations


def date_est_recente(date_str):
    if not date_str:
        return False

    try:
        date_obs = datetime.fromisoformat(
            date_str.replace("Z", "+00:00")
        )
        limite = datetime.now(timezone.utc) - timedelta(
            hours=DELAI_HEURES
        )
        return date_obs >= limite
    except (ValueError, TypeError):
        return False


def creer_geojson(stations, observations):
    features = []

    for station in stations:
        longitude = station.get("longitude_station")
        latitude = station.get("latitude_station")

        if longitude is None or latitude is None:
            continue

        code = station.get("code_station")
        mesures = observations.get(code, {})

        mesure_q = mesures.get("Q")
        mesure_h = mesures.get("H")

        debit = mesure_q.get("valeur") if mesure_q else None
        hauteur = mesure_h.get("valeur") if mesure_h else None

        date_debit = mesure_q.get("date") if mesure_q else None
        date_hauteur = mesure_h.get("date") if mesure_h else None

        q_recent = date_est_recente(date_debit)

        properties = {
            "code_station": code,
            "code_site": station.get("code_site"),
            "nom": station.get("libelle_station"),
            "cours_eau": station.get("libelle_cours_eau"),
            "commune": station.get("libelle_commune"),

            "debit_ls": debit,
            "debit_m3s": (
                float(debit) / 1000 if debit is not None else None
            ),
            "date_debit": date_debit,

            "hauteur_mm": hauteur,
            "hauteur_m": (
                float(hauteur) / 1000 if hauteur is not None else None
            ),
            "date_hauteur": date_hauteur,

            "mesure_q_recente": q_recent,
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
    observations = recuperer_observations()

    geojson = creer_geojson(stations, observations)

    with open(
        "stations_hydrologie.geojson",
        "w",
        encoding="utf-8"
    ) as fichier:
        json.dump(geojson, fichier, ensure_ascii=False)

    avec_q = sum(
        1 for f in geojson["features"]
        if f["properties"]["debit_ls"] is not None
    )

    avec_h = sum(
        1 for f in geojson["features"]
        if f["properties"]["hauteur_mm"] is not None
    )

    q_recent = sum(
        1 for f in geojson["features"]
        if f["properties"]["mesure_q_recente"]
    )

    print("--------------------------------")
    print(f"Stations récupérées : {len(stations)}")
    print(f"Points GeoJSON créés : {len(geojson['features'])}")
    print(f"Stations avec débit Q : {avec_q}")
    print(f"Stations avec hauteur H : {avec_h}")
    print(f"Débits récents (72 h) : {q_recent}")
    print("--------------------------------")


if __name__ == "__main__":
    main()
