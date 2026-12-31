
import json
import requests
import time

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone, timedelta


API = "https://hubeau.eaufrance.fr/api/v2/hydrometrie"
URL_STATIONS = f"{API}/referentiel/stations"
URL_OBSERVATIONS = f"{API}/observations_tr"

URL_DREAL = "https://geobretagne.fr/geoserver/dreal_b/ows"

DELAI_HEURES = 72
NB_WORKERS = 15
NB_TENTATIVES = 3


# --------------------------------------------------
# 1. RECUPERATION DES STATIONS HUB'EAU
# --------------------------------------------------

def recuperer_stations():
    stations = []
    url = URL_STATIONS

    params = {
        "format": "json",
        "size": 10000,
        "en_service": 1
    }

    while url:
        print("Téléchargement des stations Hub'Eau...")

        response = requests.get(
            url,
            params=params,
            timeout=120
        )
        response.raise_for_status()

        resultat = response.json()
        stations.extend(resultat.get("data", []))

        url = resultat.get("next")
        params = None

    print(f"Stations récupérées : {len(stations)}")

    return stations


# --------------------------------------------------
# 2. RECUPERATION DES REFERENCES DREAL
# --------------------------------------------------

def recuperer_references_dreal():

    print("Téléchargement des références DREAL...")

    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": "dreal_b:qry_debits_metropole",
        "count": 5000,
        "outputFormat": "application/json"
    }

    response = requests.get(
        URL_DREAL,
        params=params,
        timeout=120
    )

    response.raise_for_status()

    resultat = response.json()

    references = {}

    for feature in resultat.get("features", []):

        props = feature.get("properties", {})

        code = props.get("code_site_hydro")

        if not code:
            continue

        references[code] = props

    print(
        f"Références DREAL récupérées : {len(references)}"
    )

    return references


# --------------------------------------------------
# 3. RECUPERATION DES DERNIERES MESURES HUB'EAU
# --------------------------------------------------

def interroger_station(code, grandeur):

    params = {
        "code_entite": code,
        "grandeur_hydro": grandeur,
        "sort": "desc",
        "size": 1,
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

            derniere = data[0]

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
                        grandeur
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
                print(
                    f"Requêtes terminées : {i}/{len(taches)}"
                )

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


# --------------------------------------------------
# 4. FRAICHEUR DES MESURES
# --------------------------------------------------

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


# --------------------------------------------------
# 5. CONVERSION DES VALEURS DREAL
# --------------------------------------------------

def nombre(valeur):

    if valeur is None:
        return None

    try:

        resultat = float(valeur)

        if resultat < 0:
            return None

        return resultat

    except (ValueError, TypeError):

        return None


# --------------------------------------------------
# 6. CLASSIFICATION HYDROLOGIQUE
# --------------------------------------------------

def classifier_debit(reference):

    if not reference:
        return "gris", "#808080"

    courant = nombre(reference.get("qmm_courant"))

    q10_sec = nombre(reference.get("qmm10_sec"))
    q5_sec = nombre(reference.get("qmm5_sec"))
    q3_sec = nombre(reference.get("qmm3_sec"))

    q2 = nombre(reference.get("qmm2"))

    q3_humide = nombre(reference.get("qmm3_humide"))
    q5_humide = nombre(reference.get("qmm5_humide"))
    q10_humide = nombre(reference.get("qmm10_humide"))

    seuils = [
        q10_sec,
        q5_sec,
        q3_sec,
        q2,
        q3_humide,
        q5_humide,
        q10_humide
    ]

    if courant is None or any(v is None for v in seuils):
        return "gris", "#808080"

    # Les seuils doivent être croissants.
    if seuils != sorted(seuils):
        return "gris", "#808080"

    if courant < q10_sec:
        return "tres_faible", "#800080"

    elif courant < q5_sec:
        return "faible", "#ff0000"

    elif courant < q3_sec:
        return "bas", "#ff8c00"

    elif courant < q2:
        return "inferieur_normal", "#ffff00"

    elif courant < q3_humide:
        return "normal", "#008000"

    elif courant < q5_humide:
        return "fort", "#00a5ff"

    elif courant < q10_humide:
        return "tres_fort", "#0000ff"

    else:
        return "exceptionnellement_fort", "#000080"


# --------------------------------------------------
# 7. CREATION DU GEOJSON
# --------------------------------------------------

def creer_geojson(stations, observations, references):

    features = []

    compteurs = {
        "gris": 0,
        "tres_faible": 0,
        "faible": 0,
        "bas": 0,
        "inferieur_normal": 0,
        "normal": 0,
        "fort": 0,
        "tres_fort": 0,
        "exceptionnellement_fort": 0
    }

    correspondances = 0

    for station in stations:

        longitude = station.get("longitude_station")
        latitude = station.get("latitude_station")

        if longitude is None or latitude is None:
            continue

        code = station.get("code_station")
        code_site = station.get("code_site")

        mesures = observations.get(code, {})

        mesure_q = mesures.get("Q")
        mesure_h = mesures.get("H")

        debit = mesure_q.get("valeur") if mesure_q else None
        hauteur = mesure_h.get("valeur") if mesure_h else None

        date_debit = mesure_q.get("date") if mesure_q else None
        date_hauteur = mesure_h.get("date") if mesure_h else None

        q_recent = date_est_recente(date_debit)

        if debit is None:

            debit_statut = "Aucune mesure disponible"

        elif q_recent:

            debit_statut = "Mesure à jour"

        else:

            debit_statut = (
                "Non mis à jour au cours des 3 derniers jours"
            )

        # Recherche de la référence DREAL
        reference = references.get(code_site)

        if reference:
            correspondances += 1

        classe, couleur = classifier_debit(reference)

        compteurs[classe] += 1

        # Valeurs DREAL
        qmm_courant = (
            nombre(reference.get("qmm_courant"))
            if reference else None
        )

        properties = {

            "code_station": code,
            "code_site": code_site,

            "nom": station.get("libelle_station"),
            "cours_eau": station.get("libelle_cours_eau"),
            "commune": station.get("libelle_commune"),

            # Mesures Hub'Eau
            "debit_statut": debit_statut,
            "debit_ls": debit,

            "debit_m3s": (
                float(debit) / 1000
                if debit is not None else None
            ),

            "date_debit": date_debit,

            "hauteur_mm": hauteur,

            "hauteur_m": (
                float(hauteur) / 1000
                if hauteur is not None else None
            ),

            "date_hauteur": date_hauteur,

            "mesure_q_recente": q_recent,

            # Références DREAL
            "qmm_courant": qmm_courant,

            "qmm_debut": (
                reference.get("debut_calcul_moyenne")
                if reference else None
            ),

            "qmm_fin": (
                reference.get("fin_calcul_moyenne")
                if reference else None
            ),

            "qmm10_humide": (
                nombre(reference.get("qmm10_humide"))
                if reference else None
            ),

            "qmm5_humide": (
                nombre(reference.get("qmm5_humide"))
                if reference else None
            ),

            "qmm3_humide": (
                nombre(reference.get("qmm3_humide"))
                if reference else None
            ),

            "qmm2": (
                nombre(reference.get("qmm2"))
                if reference else None
            ),

            "qmm3_sec": (
                nombre(reference.get("qmm3_sec"))
                if reference else None
            ),

            "qmm5_sec": (
                nombre(reference.get("qmm5_sec"))
                if reference else None
            ),

            "qmm10_sec": (
                nombre(reference.get("qmm10_sec"))
                if reference else None
            ),

            # Classe et couleur
            "qmm_classe": classe,
            "qmm_couleur": couleur,

            "classe_debit": classe

        }

        features.append({

            "type": "Feature",

            "geometry": {
                "type": "Point",
                "coordinates": [longitude, latitude]
            },

            "properties": properties

        })

    print("--------------------------------")
    print(f"Correspondances DREAL : {correspondances}")
    print(f"Stations sans référence : {compteurs['gris']}")

    for classe, total in compteurs.items():
        print(f"{classe} : {total}")

    print("--------------------------------")

    return {

        "type": "FeatureCollection",
        "name": "Hydrologie France",

        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),

        "features": features

    }


# --------------------------------------------------
# 8. PROGRAMME PRINCIPAL
# --------------------------------------------------

def main():

    debut = time.time()

    stations = recuperer_stations()

    references = recuperer_references_dreal()

    observations = recuperer_observations(stations)

    geojson = creer_geojson(
        stations,
        observations,
        references
    )

    with open(
        "stations_hydrologie.geojson",
        "w",
        encoding="utf-8"
    ) as fichier:

        json.dump(
            geojson,
            fichier,
            ensure_ascii=False
        )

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
