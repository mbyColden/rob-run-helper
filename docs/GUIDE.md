# Guide détaillé

[← Retour au README](../README.md)

## Premier lancement

Lance le helper, puis ouvre n'importe quel inventaire en jeu (même vide). Il mesure la grille, en déduit la taille des objets et apprend l'aspect du bouton « ESC FERMER », qui lui sert à savoir quand un inventaire est ouvert. Le message « Prêt ! » s'affiche après quelques secondes.

Si tu changes de résolution, il recommence tout seul. Si quelque chose semble décalé, clique sur **Recalibrer** dans les réglages (ou **F7**) avec un inventaire ouvert.

## Réglages (F1)

Le menu s'ouvre avec **F1** ou en double-cliquant sur l'icône près de l'horloge. Chaque changement s'applique tout de suite et est gardé pour la prochaine fois.

- **Collections à encadrer** : or (caisses à 500K), violet (150K), vert (50K), et le panneau des collections. Un objet d'une caisse désactivée garde seulement son prix.
- **Affichage** : clés, prix de tous les objets, quantités des piles, et un prix minimum pour masquer les petits prix.
- **Détection** : scan automatique, et la sensibilité (« Large » trouve plus d'objets, « Prudente » se trompe moins).

## Bases raidées (F2)

Ouvre la carte (la grande carte, un district zoomé ou la carte en partie), vise une base avec la souris et appuie sur **F2** : elle est marquée avec un chrono. Le repère est rouge juste après le raid, devient orange, puis vert « raidable ? » une fois le délai passé (1 h par défaut, réglable). **F2** sur une marque la retire.

Les marques restent en place quand tu zoomes ou déplaces la carte : le helper reconnaît la carte à son dessin, et apprend tout seul les niveaux de zoom au fur et à mesure. Dans la vue avec les numéros, chaque base raidée est marquée. Quand tu dézoomes, les bases proches sont regroupées en un seul repère (« 3 bases raidées · il y a 6 min »).

Sur la carte en partie, rien n'est figé : chaque partie place ses maisons ailleurs, et elles peuvent bouger un peu avec le zoom. Le helper se repère sur le décor (routes, zones), qui lui ne change pas, puis chaque marque cherche sa maison à l'écran à chaque image et se pose dessus. Une marque retient la disposition des maisons de sa partie : elle ne s'affiche que dans cette partie-là, et le panneau « Cette partie » ne liste que ses bases. Ta propre base (la maison verte) ne peut pas être marquée.

L'onglet **Raids** du menu (F1) liste toutes les bases : tu peux les renommer (« Hautes-Terres #23 »), ajouter une note (pseudo, défenses…), relancer le chrono si tu la raides à nouveau, ou la retirer.

## Touches

| Touche | Action |
|---|---|
| **F1** | Ouvre les réglages |
| **F2** | Marque / démarque la base sous la souris (carte) |
| **F9** | Met en pause ou relance le scan automatique |
| **F8** | Scan manuel immédiat |
| **F10** | Efface l'affichage |
| **F7** | Recalibrer |
| **F6** | Corrige l'objet sous la souris (voir plus bas) |
| **Ctrl+F6** | Enregistre une capture d'écran (pour signaler un souci) |
| **Ctrl+F12** | Quitter |

## Corriger une erreur (F6)

Souris sur l'objet, **F6**, tape son nom, Entrée. **Pas ça** retire un cadre faux. Le helper retient la correction sur ce PC et la réutilise à chaque scan. **Oublier les corrections** dans le menu efface tout.

## Si le jeu change

Prix mis à jour au lancement puis toutes les 6 h ; une réponse anormale de MetaForge est ignorée et les derniers prix valides restent. Prix trop vieux, icônes manquantes ou interface non reconnue : un ⚠ s'affiche dans le menu. Taille d'interface changée en jeu : réglage refait tout seul.

## Autres commandes

À lancer dans un terminal ouvert dans le dossier :

- `start.bat sets` (ou `RobRunHelper.exe sets`) liste toutes les collections, de la plus rentable à la moins rentable.
- `start.bat keys` liste toutes les clés et ce qu'elles ouvrent.
- `start.bat test capture.png` lance la reconnaissance sur une capture et crée `capture-marked.png`.

## Réglages avancés

Tout est dans `%LOCALAPPDATA%\RobRunHelper\config.json` (bouton **Dossier** du menu). Le menu couvre l'essentiel ; ces options-là sont seulement dans le fichier :

- `other_threshold` (0.85) : sensibilité pour les prix des objets hors collection, plus stricte pour éviter un mauvais prix.
- `scan_interval` (0.1) : pause entre deux scans quand un inventaire est ouvert.
- `scan_area` : zone d'écran scannée, en fractions de l'écran. `region` force une zone en pixels.
- `panel_x`, `panel_y` placent le panneau des collections. `ui_scale` règle la taille des étiquettes et du panneau.
- `hotkeys` permet de changer les touches, par exemple `"scan": "ctrl+F8"`.

En cas de souci, le journal `helper.log` est dans le même dossier.

## Limites connues

- La reconnaissance se fait par l'icône. Des objets qui ont exactement le même dessin, comme les 14 clés de coffre qui ne diffèrent que par la couleur, peuvent parfois être confondus.
- Un objet à moitié caché, par exemple pendant que tu le déplaces, n'est pas reconnu tant qu'il n'est pas posé.
- À l'ouverture d'un inventaire, les objets de collection et les clés s'affichent en premier (environ 0,2 s), les prix juste après. Ensuite, seules les cases qui changent sont analysées à nouveau : un inventaire immobile ne coûte presque rien au processeur.

## Vérifier le `.exe` toi-même

- **Construit par GitHub, pas à la main :** le `.exe` de la page *Releases* est compilé automatiquement par GitHub Actions à partir du code du dépôt (voir [`.github/workflows/release.yml`](../.github/workflows/release.yml)). Personne n'envoie de fichier à la main.
- **Preuve de provenance signée :** chaque version est accompagnée d'une attestation signée par GitHub. Tu peux la vérifier avec
  `gh attestation verify RobRunHelper-vX.Y.Z-windows.zip --repo <propriétaire>/rob-run-helper`.
- **Empreinte SHA-256 :** elle est publiée avec chaque version. Sous Windows, tu peux la comparer avec `Get-FileHash RobRunHelper-*.zip`.
- **VirusTotal :** envoie le zip sur [virustotal.com](https://www.virustotal.com), ou colle son SHA-256 dans l'onglet *Search*. Le lien du scan de chaque version peut aussi être ajouté dans ses notes de version.
- **Compilé avec Nuitka**, en un seul `.exe`. Une version en dossier (le zip) est aussi publiée : les antivirus s'en méfient moins qu'un `.exe` qui se décompresse lui-même.

Le `.exe` n'est pas (encore) signé numériquement. Windows SmartScreen peut donc afficher « Windows a protégé votre ordinateur » : clique sur *Informations complémentaires*, puis *Exécuter quand même*. Si tu préfères, utilise l'option « depuis le code source » ci-dessous.

## Option sans .exe : depuis le code source

1. Installe **Python 3.10+** depuis https://www.python.org/downloads/ et coche « Add python.exe to PATH ».
2. Télécharge le dépôt (*Code* → *Download ZIP*) et dézippe-le.
3. Double-clique sur `start.bat`. Au premier lancement, il installe numpy, opencv, mss, pillow et pystray.

## Pour les développeurs

- Tests : `pip install -r requirements.txt pytest && python -m pytest`. Les tests de reconnaissance sur de vraies captures sont ignorés si `tests/fixtures/` est absent, ce qui est le cas sur GitHub.
- Publier une version : sur GitHub, va dans *Releases*, puis *Draft a new release*, crée un tag `vX.Y.Z` et clique sur *Publish release*. GitHub Actions teste, compile et ajoute le `.exe` à la Release.
- **Signature du code (plus tard) :** les projets open source peuvent obtenir un certificat gratuit via la [SignPath Foundation](https://signpath.org/). Une fois le projet accepté, il suffit d'ajouter l'étape `signpath/github-action-submit-signing-request` dans `release.yml`, entre « Build with Nuitka » et « Package », pour signer `RobRunHelper.exe`. SmartScreen n'affichera alors plus d'avertissement.

