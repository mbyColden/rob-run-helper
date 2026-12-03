# ROB RUN helper

Un overlay en jeu pour ROB RUN. Dès que tu ouvres un inventaire (ton sac, un coffre, le coffre d'une voiture...), il scanne tout seul et :

- **encadre les objets de collection**, c'est-à-dire tout ce qui sert à remplir une Table de collection. La couleur indique la valeur de la caisse : **orange** pour 500k $, **violet** pour 150k $ et **vert** pour 50k $ ;
- **encadre les clés** en bleu, avec ce qu'elles ouvrent ;
- affiche **en tout petit le prix de chaque objet** dans le coin de sa case. Les piles sont gérées : le nombre en bas à droite est lu, et le prix affiché est le total, par exemple `$14k (2x)`. Au-dessus de 10k $, le prix passe en jaune ;
- affiche à gauche un **panneau des collections**, avec les sets que tu peux compléter, ce que tu as (✓), ce qui manque (✗), ce qui n'est pas encore en quantité suffisante (◐, par exemple `Alcohol 7/10`), et le gain par rapport à la revente.

L'affichage utilise une vraie transparence Windows : cadres lumineux aux coins arrondis, étiquettes et panneau semi-transparents dans le style de l'interface du jeu. Il est invisible pour les captures et les clics le traversent. Quand tu fermes l'inventaire, tout s'efface. Hors inventaire, l'outil ne fait qu'un minuscule test toutes les 0,2 s, donc il n'a pas d'impact sur tes FPS.

Les données (objets, prix, collections, clés) viennent de [MetaForge](https://metaforge.app/rob-run) et se mettent à jour automatiquement toutes les 6 h. Les patchs sont donc suivis.

## Sécurité et confiance

Ce projet est **open source** : tout le code est dans ce dépôt, et tu peux le lire avant de lancer quoi que ce soit.

**Ce que fait l'outil :**
- il fait des captures de ton écran, **en mémoire uniquement**, pour reconnaître les icônes des objets (comme OBS ou un outil de capture) ;
- il dessine dans sa propre fenêtre transparente, que les clics traversent ;
- il télécharge les données **publiques** de MetaForge (prix, collections, clés, icônes), c'est sa seule activité réseau ;
- il enregistre ses réglages et son cache dans `%LOCALAPPDATA%\RobRunHelper`.

**Ce qu'il ne fait jamais :**
- lire, modifier ou injecter quoi que ce soit dans le jeu (ni mémoire, ni fichiers, ni processus) ;
- envoyer des touches ou des clics au jeu ;
- envoyer tes captures, tes données ou des statistiques sur internet (aucune télémétrie) ;
- demander les droits administrateur.

Les raccourcis clavier passent par l'API Windows standard `RegisterHotKey` : il n'y a pas de keylogger ni de hook clavier.

**Anti-cheat (Easy Anti-Cheat) :** comme l'outil ne touche jamais au processus du jeu, le risque est bien plus faible qu'avec n'importe quel outil qui le fait. Aucun outil tiers n'est pour autant « officiellement autorisé » tant que les développeurs ne le disent pas : à utiliser en connaissance de cause.

### Comment vérifier le `.exe` toi-même

- **Construit par GitHub, pas à la main :** le `.exe` de la page *Releases* est compilé automatiquement par GitHub Actions à partir du code du dépôt (voir [`.github/workflows/release.yml`](.github/workflows/release.yml)). Personne n'envoie de fichier à la main.
- **Preuve de provenance signée :** chaque version est accompagnée d'une attestation signée par GitHub. Tu peux la vérifier avec
  `gh attestation verify RobRunHelper-vX.Y.Z-windows.zip --repo <propriétaire>/rob-run-helper`.
- **Empreinte SHA-256 :** elle est publiée avec chaque version. Sous Windows, tu peux la comparer avec `Get-FileHash RobRunHelper-*.zip`.
- **VirusTotal :** envoie le zip sur [virustotal.com](https://www.virustotal.com), ou colle son SHA-256 dans l'onglet *Search*. Le lien du scan de chaque version peut aussi être ajouté dans ses notes de version.
- **Compilé avec Nuitka**, en dossier et non en `.exe` qui s'auto-extrait, ce qui déclenche beaucoup moins de faux positifs antivirus.

Le `.exe` n'est pas (encore) signé numériquement. Windows SmartScreen peut donc afficher « Windows a protégé votre ordinateur » : clique sur *Informations complémentaires*, puis *Exécuter quand même*. Si tu préfères, utilise l'option « depuis le code source » ci-dessous.

## Installation

### Option 1 : le `.exe` (le plus simple)

1. Va sur la page **Releases** du dépôt et télécharge `RobRunHelper-vX.Y.Z-windows.zip`.
2. Dézippe-le où tu veux, puis lance **`RobRunHelper.exe`**. Il n'y a rien d'autre à installer.
3. Laisse la fenêtre noire ouverte pendant que tu joues. La fermer arrête l'overlay.

### Option 2 : depuis le code source (pour ceux qui veulent tout voir)

1. Installe **Python 3.10+** depuis https://www.python.org/downloads/ et coche « Add python.exe to PATH ».
2. Télécharge le dépôt (bouton *Code* puis *Download ZIP*) et dézippe-le.
3. Double-clique sur **`start.bat`**. Au premier lancement, il installe 4 paquets connus (numpy, opencv, mss, pillow).

Dans les deux cas, il faut une connexion internet au premier lancement pour télécharger les données et les icônes. Le jeu doit être en **plein écran fenêtré (borderless)** ou en fenêtré.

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

## Crédits

- Données des objets, prix, collections et clés : [MetaForge](https://metaforge.app/rob-run). Merci à eux ! Elles sont téléchargées depuis leur site à l'utilisation et ne sont pas redistribuées dans ce dépôt.
- Police Roboto : Google, licence Apache 2.0.
- Projet non officiel, sans lien avec les développeurs de ROB RUN ni avec MetaForge. ROB RUN et ses images appartiennent à leurs propriétaires.

## Pour les développeurs

- Tests : `pip install -r requirements.txt pytest && python -m pytest`. Les tests de reconnaissance sur de vraies captures sont ignorés si `tests/fixtures/` est absent, ce qui est le cas sur GitHub.
- Publier une version : sur GitHub, va dans *Releases*, puis *Draft a new release*, crée un tag `vX.Y.Z` et clique sur *Publish release*. GitHub Actions teste, compile et ajoute le `.exe` à la Release.
- **Signature du code (plus tard) :** les projets open source peuvent obtenir un certificat gratuit via la [SignPath Foundation](https://signpath.org/). Une fois le projet accepté, il suffit d'ajouter l'étape `signpath/github-action-submit-signing-request` dans `release.yml`, entre « Build with Nuitka » et « Package », pour signer `RobRunHelper.exe`. SmartScreen n'affichera alors plus d'avertissement.

## Licence

MIT, voir [LICENSE](LICENSE).
