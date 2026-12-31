
import requests
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta

API = "https://hubeau.eaufrance.fr/api/v2/hydrometrie/observations_tr"

# Test sur 500 stations
NB_STATIONS = 10000
NB_WORKERS = 15
DELAI_HEURES = 72


def recuperer_stations():
    url = (
        "https://hubeau.eaufrance.fr/api/v2/"
        "hydrometrie/referentiel/stations"
    )

    r = requests.get(
        url,
        params={"format": "json", "size": 10000, "en_service": 1},
        timeout=60
    )
    r.raise_for_status()
    return r.json()["data"][:NB_STATIONS]


def interroger_station(code, grandeur, date_limite):
    params = {
        "code_entite": code,
        "grandeur_hydro": grandeur,
        "date_debut_obs": date_limite,
        "sort": "desc",
        "timestep": 60,
        "size": 20000,
        "fields": "code_station,grandeur_hydro,date_obs,resultat_obs"
    }

    r = requests.get(API, params=params, timeout=60)
    r.raise_for_status()

    data = r.json().get("data", [])

    if not data:
        return code, grandeur, None

    derniere = max(data, key=lambda x: x["date_obs"])

    return code, grandeur, {
        "date": derniere["date_obs"],
        "valeur": derniere["resultat_obs"]
    }


def main():
    debut = time.time()

    stations = recuperer_stations()
    date_limite = (
        datetime.now(timezone.utc) - timedelta(hours=DELAI_HEURES)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")

    taches = []
    resultats = {}
    erreurs = 0

    with ThreadPoolExecutor(max_workers=NB_WORKERS) as executor:
        for station in stations:
            code = station.get("code_station")
            if code:
                for grandeur in ("Q", "H"):
                    taches.append(
                        executor.submit(
                            interroger_station,
                            code,
                            grandeur,
                            date_limite
                        )
                    )

        for tache in as_completed(taches):
            try:
                code, grandeur, mesure = tache.result()

                if code not in resultats:
                    resultats[code] = {}

                resultats[code][grandeur] = mesure

            except Exception as e:
                erreurs += 1
                print("Erreur :", str(e)[:150])

    duree = time.time() - debut

    avec_q = sum(
        1 for m in resultats.values() if m.get("Q")
    )
    avec_h = sum(
        1 for m in resultats.values() if m.get("H")
    )

    print("--------------------------------")
    print("TEST OPTIMISATION HUB'EAU")
    print("Stations testées :", len(stations))
    print("Requêtes prévues :", len(taches))
    print("Stations avec Q :", avec_q)
    print("Stations avec H :", avec_h)
    print("Erreurs :", erreurs)
    print("Durée :", round(duree, 1), "secondes")
    print("--------------------------------")


if __name__ == "__main__":
    main()
