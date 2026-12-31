
import json
import requests
import time

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta

API = "https://hubeau.eaufrance.fr/api/v2/hydrometrie"
URL_STATIONS = f"{API}/referentiel/stations"
URL_OBSERVATIONS = f"{API}/observations_tr"

DELAI_HEURES = 72
NB_WORKERS = 15
NB_TENTATIVES = 3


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

    print(f"Stations récupérées : {len(stations)}")
    return stations


def interroger_station(code, grandeur, date_limite):
    params = {
        "code_entite": code,
        "grandeur_hydro": grandeur,
        "date_debut_obs": date_limite,
        "sort": "desc",
        "timestep": 60,
        "size": 20000,
        "fields": (
            "code_station,grandeur_hydro,"
            "date_obs,resultat_obs"
        )
    }

    for tentative in range(1, NB_TENTATIVES + 1):
        try:
            response = requests.get(
                URL_OBSERVATIONS,
                params=params,
                timeout=60
            )
            response.raise_for_status()

            data = response.json().get("data", [])

            if not data:
                return code, grandeur, None

            derniere = max(
                data,
                key=lambda x: x["date_obs"]
            )

            return code, grandeur, {
                "date": derniere["date_obs"],
                "valeur": derniere["resultat_obs"]
            }

        except Exception:
            if tentative == NB_TENTATIVES:
                raise

            time.sleep(tentative * 2)

    return code, grandeur, None


def recuperer_observations(stations):
    observations = {}

    date_limite = (
        datetime.now(timezone.utc)
        - timedelta(hours=DELAI_HEURES)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")

    taches = []
    erreurs = []

    print("Interrogation des stations Hub'Eau...")

    with ThreadPoolExecutor(max_workers=NB_WORKERS) as executor:

        for station in stations:
            code = station.get("code_station")

            if not code:
                continue

            for grandeur in ("Q", "H"):
                taches.append(
                    executor.submit(
                        interroger_station,
                        code,
                        grandeur,
                        date_limite
                    )
                )

        print(f"Requêtes prévues : {len(taches)}")

        for i, tache in enumerate(as_completed(taches), 1):
            try:
                code, grandeur, mesure = tache.result()

                if code not in observations:
                    observations[code] = {}

                observations[code][grandeur] = mesure

            except Exception as e:
                erreurs.append(str(e))

            if i % 500 == 0:
                print(f"Requêtes terminées : {i}/{len(taches)}")

    print(f"Requêtes terminées : {len(taches)}")
    print(f"Erreurs définitives : {len(erreurs)}")

    if erreurs:
        for erreur in erreurs[:10]:
            print("Erreur :", erreur[:200])

        raise RuntimeError(
            "Traitement interrompu : des requêtes Hub'Eau ont échoué."
        )

    avec_q = sum(
        1 for m in observations.values() if m.get("Q")
    )
    avec_h = sum(
        1 for m in observations.values() if m.get("H")
    )

    print(f"Stations avec Q : {avec_q}")
    print(f"Stations avec H : {avec_h}")

    return observations


def date_est_recente(date_str):
    if not date_str:
        return False

    try:
        date_obs = datetime.fromisoformat(
            date_str.replace("Z", "+00:00")
        )

        limite = (
            datetime.now(timezone.utc)
            - timedelta(hours=DELAI_HEURES)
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
    debut = time.time()

    stations = recuperer_stations()
    observations = recuperer_observations(stations)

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
    print(f"Durée : {round(time.time() - debut, 1)} secondes")
    print("--------------------------------")


if __name__ == "__main__":
    main()
