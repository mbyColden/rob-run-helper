# Guide détaillé

[← Retour au README](../README.md)

## Première fois : calibrer (une seule fois)

1. En jeu, ouvre un inventaire où se trouve **au moins un objet de collection ou une clé**.
2. Appuie sur **F7**. Ça prend jusqu'à une minute, puis le message « Calibré ! » s'affiche.

L'outil apprend alors la taille des objets, la taille des cases et l'aspect du bouton « ESC FERMER », qui lui sert à savoir quand un inventaire est ouvert. C'est enregistré : à refaire seulement si tu changes de résolution, d'échelle d'interface ou de langue.

## Touches

| Touche | Action |
|---|---|
| **F9** | Met en pause ou relance le scan automatique |
| **F8** | Scan manuel immédiat |
| **F10** | Efface l'affichage |
| **F7** | Calibrer |
| **F6** | Enregistre une capture d'écran (pratique pour me signaler un oubli ou une erreur) |
| **Ctrl+F12** | Quitter |

## Autres commandes

À lancer dans un terminal ouvert dans le dossier :

- `start.bat sets` (ou `RobRunHelper.exe sets`) liste toutes les collections, de la plus rentable à la moins rentable.
- `start.bat keys` liste toutes les clés et ce qu'elles ouvrent.
- `start.bat test capture.png` lance la reconnaissance sur une capture et crée `capture-marked.png`.

## Réglages

Les réglages sont dans `%LOCALAPPDATA%\RobRunHelper\config.json`, créé au premier lancement :

- `threshold` (0.80) vaut pour les objets de collection et les clés. Monte-le à 0.85 en cas de faux cadres, baisse-le à 0.75 si des objets sont oubliés.
- `other_threshold` (0.85) est le même réglage pour les prix des autres objets. Il est plus strict pour éviter d'afficher un mauvais prix.
- `show_all_prices` (true) affiche le petit prix sur tous les objets. `min_price_to_show` masque les prix en dessous d'un montant.
- `read_stacks` (true) active la lecture des quantités.
- `scan_interval` (0.4) est la pause entre deux scans quand un inventaire est ouvert.
- `scan_area` est la zone d'écran scannée, en fractions de l'écran. `region` force une zone en pixels.
- `panel_x`, `panel_y` placent le panneau des collections. `ui_scale` règle la taille des étiquettes et du panneau (par défaut, elle s'adapte à la hauteur de l'écran).
- `hotkeys` permet de changer les touches, par exemple `"scan": "ctrl+F8"`.

## Limites connues

- La reconnaissance se fait par l'icône. Des objets qui ont exactement le même dessin, comme les 14 clés de coffre qui ne diffèrent que par la couleur, peuvent parfois être confondus.
- Un objet à moitié caché, par exemple pendant que tu le déplaces, n'est pas reconnu tant qu'il n'est pas posé.
- Avec les prix de tous les objets, un scan prend environ une seconde sur un PC de jeu, donc l'affichage suit avec un léger retard. Mettre `show_all_prices` à false le rend environ 3 fois plus rapide.

## Limites connues

- La reconnaissance se fait par l'icône. Des objets qui ont exactement le même dessin, comme les 14 clés de coffre qui ne diffèrent que par la couleur, peuvent parfois être confondus.
- Un objet à moitié caché, par exemple pendant que tu le déplaces, n'est pas reconnu tant qu'il n'est pas posé.
- Avec les prix de tous les objets, un scan prend environ une seconde sur un PC de jeu, donc l'affichage suit avec un léger retard. Mettre `show_all_prices` à false le rend environ 3 fois plus rapide.

## Vérifier le `.exe` toi-même

- **Construit par GitHub, pas à la main :** le `.exe` de la page *Releases* est compilé automatiquement par GitHub Actions à partir du code du dépôt (voir [`.github/workflows/release.yml`](../.github/workflows/release.yml)). Personne n'envoie de fichier à la main.
- **Preuve de provenance signée :** chaque version est accompagnée d'une attestation signée par GitHub. Tu peux la vérifier avec
  `gh attestation verify RobRunHelper-vX.Y.Z-windows.zip --repo <propriétaire>/rob-run-helper`.
- **Empreinte SHA-256 :** elle est publiée avec chaque version. Sous Windows, tu peux la comparer avec `Get-FileHash RobRunHelper-*.zip`.
- **VirusTotal :** envoie le zip sur [virustotal.com](https://www.virustotal.com), ou colle son SHA-256 dans l'onglet *Search*. Le lien du scan de chaque version peut aussi être ajouté dans ses notes de version.
- **Compilé avec Nuitka**, en dossier et non en `.exe` qui s'auto-extrait, ce qui déclenche beaucoup moins de faux positifs antivirus.

Le `.exe` n'est pas (encore) signé numériquement. Windows SmartScreen peut donc afficher « Windows a protégé votre ordinateur » : clique sur *Informations complémentaires*, puis *Exécuter quand même*. Si tu préfères, utilise l'option « depuis le code source » ci-dessous.

## Option sans .exe : depuis le code source

1. Installe **Python 3.10+** depuis https://www.python.org/downloads/ et coche « Add python.exe to PATH ».
2. Télécharge le dépôt (*Code* → *Download ZIP*) et dézippe-le.
3. Double-clique sur `start.bat`. Au premier lancement, il installe numpy, opencv, mss et pillow.

## Pour les développeurs

- Tests : `pip install -r requirements.txt pytest && python -m pytest`. Les tests de reconnaissance sur de vraies captures sont ignorés si `tests/fixtures/` est absent, ce qui est le cas sur GitHub.
- Publier une version : sur GitHub, va dans *Releases*, puis *Draft a new release*, crée un tag `vX.Y.Z` et clique sur *Publish release*. GitHub Actions teste, compile et ajoute le `.exe` à la Release.
- **Signature du code (plus tard) :** les projets open source peuvent obtenir un certificat gratuit via la [SignPath Foundation](https://signpath.org/). Une fois le projet accepté, il suffit d'ajouter l'étape `signpath/github-action-submit-signing-request` dans `release.yml`, entre « Build with Nuitka » et « Package », pour signer `RobRunHelper.exe`. SmartScreen n'affichera alors plus d'avertissement.

