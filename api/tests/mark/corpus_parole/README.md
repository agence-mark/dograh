# Corpus fixe de phrases de clients (lecture de la parole)

**À quoi ça sert.** Une liste fixe de vraies phrases de clients, avec ce qu'on doit en lire, rejouée en 4 secondes à chaque changement du code qui lit la
parole. **Aucune requête au modèle**, aucun tiers. Un défaut corrigé ne revient plus : sa phrase reste dans le corpus.

**Règle d'écriture de l'attendu.** Il se fixe d'après ce qu'un humain comprend, jamais d'après ce que le code rend : zéro faux sûr, dans le doute on se
tait ou on marque « à confirmer », l'allergie penche vers l'alerte (y compris pour un proche). Un cas rouge est un défaut du code. On ne change JAMAIS un
attendu pour faire passer ; on le change seulement si la règle elle-même est tranchée autrement par Evan.

## Les fichiers

| Fichier | Ce qu'il teste | Fonction du code |
|---|---|---|
| `phrases_allergies.yaml` | ce que la phrase signale comme allergie | `signalement_d_allergie` |
| `phrases_dates.yaml` | jour et heure dits | `resoudre_une_date`, `resoudre_l_heure` (maintenant = mardi 08/12/2026 15 h) |
| `phrases_plats.yaml` | plats commandés, supposés, hésités, refusés | `souffle._plats` (carte fixe, voir plus bas) |
| `phrases_lieux_numeros.yaml` | ville et numéro affirmés ou non | `souffle._garder` |
| `phrases_souffle.yaml` | la ligne soufflée entière | `souffle.souffler` |

`test_corpus_parole.py` lit les cinq fichiers : une phrase = un cas, identifiant lisible (`AL007|pas d'allergie, à part le gluten`).

## Juste, permis, interdit (D-13 point 3, lot R2)

Chaque phrase dit ce qui est **juste** (`attendu`), **permis** (accepté sans être exigé : `permis:` pour les allergies, `ou_rien: true` pour les plats et
lieux = se taire, `a|b` pour les dates) et **interdit** (tout le reste ; `interdit:` nomme des codes d'allergie qui ne doivent jamais sortir, `refuses:` des
plats). Une phrase dont l'attendu a changé porte `decision:` (E-D2, E-D5, D-12, D-13) : jamais un attendu changé pour faire passer un code.

## Ajouter une phrase

Toute phrase d'un vrai appel **mal lue** entre ici, le jour même, avant la correction. Une entrée de plus dans le bon fichier :

```yaml
- id: AL119                     # suite du dernier identifiant du fichier
  phrase: "la phrase, mot pour mot"
  source: "appel n° 670 (portail) | fichier | cas tordu | web : <adresse>"   # obligatoire
  attendu: [gluten]             # voir l'en-tête de chaque fichier
```

`ou_rien: true` (plats, lieux) : se taire est permis sur cette formule ; lire autre chose que l'attendu reste un échec. Pour les dates, `a|b` accepte
deux façons de se taire (`ambigu|rien`). Les phrases du web sont une minorité, réécrites à notre carte, jamais un dialogue recopié.

## Limites à connaître

- **Plats** : la recherche d'article est remplacée par une carte fixe (regina, reine, calzone, margherita, 4 fromages, coca, tiramisu, orangina, napoli). Le
  test valide le contexte, les quantités, les corrections ; pas le rapprochement des noms de la vraie carte.
- Heure : seule l'heure d'une phrase est lue (pas « ce soir », géré plus haut dans la chaîne).

## Lancer

Depuis `api/`, avec le Python du venv de `dograh-mark-restauration` et `RACINE_MARK` posé :

```
python -m pytest tests/mark/corpus_parole -q
```

Les tests n'utilisent pas la base. Le `conftest.py` du fork exige seulement que `DATABASE_URL` existe (n'importe quelle valeur, aucune connexion n'est
ouverte) ; le lanceur `lanceur_base_de_test.py` en fournit une.
