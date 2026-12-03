# ROB RUN helper

**Un overlay pour ROB RUN qui te montre quoi garder.** Ouvre un inventaire : les objets de collection, les clés et les prix s'affichent directement sur tes cases.

![Aperçu de l'overlay en jeu](docs/img/overlay.jpg)

## Ce qu'il fait

- 🟪 **Objets de collection encadrés**, avec la couleur de la caisse : orange pour 500K, violet pour 150K, vert pour 50K.
- 💲 **Prix sur chaque objet**, avec les piles comptées (`2` × $6.9K = **$14K**).
- 🔑 **Clés repérées**, avec ce qu'elles ouvrent.
- 📋 **Panneau Collections** : ce que tu as, ce qui manque, et le gain par rapport à la revente.
- ⚡ **Automatique** : le scan se lance dès qu'un inventaire est ouvert et s'efface à la fermeture. Aucun réglage au premier lancement, et ça s'adapte tout seul si tu changes de résolution.
- 🎯 **Bases raidées** : sur la carte, **F2** marque la base sous la souris avec un chrono « il y a 12 min » qui passe au vert quand elle redevient raidable. Les marques suivent la carte quand tu zoomes ou la déplaces.
- ⚙️ **Menu de réglages** (**F1** ou l'icône près de l'horloge) : choisis les caisses à encadrer (or, violet, vert), les clés, les prix, les quantités et le panneau.

| Objets à garder | Panneau | Clés |
|---|---|---|
| ![](docs/img/items.jpg) | ![](docs/img/panel.jpg) | ![](docs/img/key.jpg) |

<p align="center"><img src="docs/img/menu.png" width="420" alt="Menu de réglages"></p>

## Installation

1. Télécharge **`RobRunHelper-vX.Y.Z.exe`** depuis la page **[Releases](../../releases/latest)**.
2. Lance-le. Il n'y a rien d'autre à installer. (Si ton antivirus râle, prends le zip de la même page : même programme, en dossier.)
3. En jeu (mode **borderless**), ouvre un inventaire. Le helper se règle tout seul et affiche « Prêt ! ».

C'est tout. **F1** ouvre les réglages, **F9** met en pause, **Ctrl+F12** quitte.

## Sécurité

- ✅ **Lit uniquement l'écran**, comme OBS. Il ne touche jamais au jeu : ni mémoire, ni fichiers, ni touches envoyées.
- ✅ **Aucune donnée envoyée** : pas de télémétrie. Sa seule activité réseau est le téléchargement des prix publics de MetaForge.
- ✅ **Pas de droits administrateur.**
- ✅ **Open source et compilé par GitHub** à partir de ce code, avec une empreinte SHA-256 et une preuve de provenance signée pour chaque version.

Windows SmartScreen peut afficher un avertissement, parce que l'exe n'est pas encore signé : clique sur *Informations complémentaires*, puis *Exécuter quand même*. Le jeu utilise Easy Anti-Cheat : l'outil n'y touche pas, mais aucun outil tiers n'est officiellement autorisé, donc à utiliser en connaissance de cause.

👉 Comment vérifier l'exe, les réglages, l'installation depuis le code source : voir le **[guide détaillé](docs/GUIDE.md)**.

## Crédits

Données : [MetaForge](https://metaforge.app/rob-run). Police : Roboto (Apache 2.0). Projet non officiel, sans lien avec les développeurs de ROB RUN ni avec MetaForge. Licence [MIT](LICENSE).
