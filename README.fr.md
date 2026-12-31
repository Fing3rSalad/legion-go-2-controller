![Legion Go 2 Controller — Plugin Decky pour Bazzite](docs/legion-go-2-controller-banner.svg)

[![Téléchargements sur GitHub (dernière version)](https://img.shields.io/github/downloads/Fing3rSalad/legion-go-2-controller/latest/total?label=T%C3%A9l%C3%A9chargements%20%28derni%C3%A8re%20version%29&logo=github)](https://github.com/Fing3rSalad/legion-go-2-controller/releases/latest)

[English](README.md)

Plugin Decky pour la Lenovo Legion Go 2 sous Bazzite, accessible depuis le menu d’accès rapide de Steam.

Le plugin suit la langue d’affichage de Steam. Il est disponible en français, en anglais, en allemand et en espagnol. Pour les autres langues, il s’affiche en anglais.

> [!WARNING]
> **InputPlumber 0.86.0 sous Bazzite peut inverser le lacet avec la manette virtuelle Steam Deck (`deck-uhid`).**
>
> - Choisis **DualSense Edge** dans Legion Go 2 Controller pour conserver les réglages gyro par défaut de Steam Input.
> - Pour garder la cible Steam Deck, ouvre les réglages **Steam Input → Gyroscope** du jeu concerné. Active **Inverser X** et règle l’**influence du roulis** sur **−100 %**. Ce contournement s’enregistre par jeu.
>
> **Le gyro DSU continue de fonctionner normalement.** Une capture synchronisée pointe vers la conversion du gyro en mouvement de stick dans Steam Input. Le rapport HID indique le sens de lacet attendu, tandis que le stick droit virtuel bouge dans le sens opposé. [Signalement à Valve pour Steam Input (#14040)](https://github.com/ValveSoftware/steam-for-linux/issues/14040) · [Signalement à InputPlumber (#844)](https://github.com/ShadowBlip/InputPlumber/issues/844)

## Fonctionnalités

| Fonction | Ce qu’elle permet |
| :--- | :--- |
| **[Manette virtuelle](#commandes)** | Basculer entre Xbox One Elite, DualSense Edge et Steam Deck avec ou sans la surcouche OpenGamepadUI. |
| **[Boost CPU](#boost-cpu)** | Désactiver le Boost CPU globalement ou le régler par jeu avec ou sans OGUI. |
| **[Protection de la batterie](#protection-de-la-batterie)** | Limiter la charge à 80 % grâce au mode de conservation Lenovo de la Legion Go 2. |
| **[Réglages et test du gyroscope](#commandes)** | Choisir Gauche, Droite ou Les deux. Tester les mouvements dans un aperçu 3D avec Steam Deck ou DualSense Edge. |
| **[Serveur Gyro DSU](#serveur-gyro-dsu)** | Transmettre les données de mouvement de la Legion Go 2 aux applications locales compatibles DSU/Cemuhook. |
| **[Boutons supplémentaires](#commandes)** | Sélectionner Desktop, Page, M1 ou M2 sur un curseur à quatre crans et choisir son action. |
| **[Vibrations](#commandes)** | Régler et tester les vibrations des manettes et activer séparément le retour haptique du pavé tactile. |
| **[Mode souris (FPS)](#commandes)** | Régler la sensibilité de la manette droite à 500, 800, 1 200 ou 1 800 DPI. |
| **[RGB des joysticks](#commandes)** | Régler l’effet, la luminosité et, selon l’effet, la couleur et la vitesse. Synchronisation avec la personnalisation Steam lorsqu’elle est disponible. |
| **[Contrôle du ventilateur](#ventilateur)** | Legion Go 2 uniquement. Choisir une vitesse fixe, une courbe commune ou une courbe par mode de puissance du micrologiciel. |
| **[Correction des commandes doublées](#masquage-du-generic-x-box-pad-en-double)** | Masquer le **Generic X-Box pad** en double dans Steam pour éviter les commandes doublées et les joueurs fantômes en multijoueur local. |
| **[Profils par jeu](#profils-par-jeu)** | Enregistrer la manette virtuelle, la source du gyro, le serveur DSU, les boutons, les vibrations et les réglages CPU par jeu. Les réglages globaux reviennent à la fermeture du jeu. |
| **[Batterie des contrôleurs](#batterie-des-contrôleurs)** | Voir le niveau de charge de chaque manette détachée à l’ouverture du panneau. |
| **[Journal de diagnostic](#journal-de-diagnostic)** | Enregistrer un rapport directement dans Téléchargements depuis la sélection des modules. |

### Visée au gyro dans Steam Input

Dans la configuration de la manette du jeu, règle l’axe horizontal du gyro selon ta prise en main.

- **Lacet + Roulis** quand les manettes bougent ensemble, fixées à la console ou réunies par un adaptateur en plastique.
- **Roulis seul** en mode séparé (*split*), avec une manette dans chaque main comme des Joy-Con.

Ces réglages ont été testés dans **Roboquest** sur Legion Go 2. Decky sélectionne les capteurs actifs et Steam Input règle l’effet de leurs mouvements sur la visée.

<p align="center">
  <a href="docs/screenshots/gyro-tester.png?raw=true"><img src="docs/screenshots/gyro-tester.png" alt="Test du gyroscope en 3D avec les capteurs physiques sélectionnés" width="56%"></a>
</p>

## Prérequis

- **Lenovo Legion Go 2** sous **Bazzite**.
- **Prise en charge expérimentale** de la **Lenovo Legion Go 1** sous **Bazzite** avec des **manettes de Legion Go 2**. Le contrôle du ventilateur et la protection de la batterie sont disponibles sur la Legion Go 2.
- **Decky Loader** et la configuration **InputPlumber** de Bazzite.
- Si **OpenGamepadUI (OGUI)** est actif, installe son extension pour changer de manette et régler le Boost CPU. Sans OGUI, Decky utilise directement InputPlumber et Linux.

Le plugin est conçu pour Bazzite. SteamOS, CachyOS et les autres distributions ne sont pas pris en charge. Certaines fonctions peuvent y être indisponibles.

## Installation

1. Télécharge le fichier `LegionGo2Controller-*.zip` depuis la [page des versions sur GitHub](https://github.com/Fing3rSalad/legion-go-2-controller/releases).
2. En mode Jeu de Steam, ouvre Decky. Active le **mode développeur**, puis choisis **Install Plugin from ZIP** dans le menu **Développeur**. Sélectionne le fichier ZIP téléchargé.
3. Si la surcouche OGUI est active, sélectionne **Installer l’extension OGUI**, puis **Relancer Steam** pour changer de manette dans Decky. Ferme les jeux en cours avant de confirmer. Si tu as désactivé la surcouche dans le portail Bazzite, redémarre la console pour passer automatiquement au **Contrôle direct via InputPlumber**.

Si tu as installé une ancienne version de test appelée **Legion Go 2 Gyro Selector**, désinstalle-la d’abord. La version actuelle reprend tes réglages existants.

Pour rechercher une version stable plus récente et lire ses notes de mise à jour GitHub, sélectionne le bouton de version en bas du plugin. Choisis **Télécharger** pour enregistrer le ZIP après vérification de son empreinte SHA-256, puis installe-le depuis le menu **Développeur** de Decky comme à l’étape 2.

## Menu d’accès rapide

Par défaut, ouvre **Legion Go 2 Controller** dans l’onglet **Decky** du menu d’accès rapide de Steam. Pour lui donner son propre onglet, installe Quick Tab et épingle **Legion Go 2 Controller** depuis sa liste de plugins installés. [Quick Tab sur GitHub](https://github.com/moi952/decky-quick-tab)

<p align="center">
  <a href="docs/screenshots/controller-and-gyro.png?raw=true"><img src="docs/screenshots/controller-and-gyro.png" alt="Manette virtuelle, source du gyroscope et serveur DSU" width="34%"></a>
  <a href="docs/screenshots/buttons-and-vibration.png?raw=true"><img src="docs/screenshots/buttons-and-vibration.png" alt="Affectation des boutons supplémentaires, vibrations et retour haptique du pavé tactile" width="30%"></a>
  <a href="docs/screenshots/fps-and-rgb.png?raw=true"><img src="docs/screenshots/fps-and-rgb.png" alt="Sensibilité du mode souris FPS et éclairage RGB des joysticks" width="31%"></a>
</p>

## Commandes

Sur Bazzite, le premier interrupteur dans **Réglages système → Sélection des modules** commande la surcouche OGUI en mode Jeu, comme dans le portail Bazzite. Redémarre la console pour appliquer le changement ou bascule à nouveau avant de redémarrer pour annuler. Les menus Steam et Decky restent accessibles. Cet interrupteur est masqué sur SteamOS.

La page principale donne accès à la manette virtuelle, au gyroscope, au DSU et aux affectations des boutons supplémentaires. Déplie **Réglages des contrôleurs** pour accéder aux vibrations, au mode souris (FPS) et au RGB des joysticks. Déplie **Réglages système** pour accéder au Boost CPU, à la protection de la batterie, au ventilateur et à la sélection des modules.

Dans **Réglages système → Sélection des modules**, tu peux masquer et désactiver chaque module séparément. Le plugin conserve tes réglages pour la prochaine activation. Désactiver **Profils par jeu** rétablit immédiatement les réglages globaux des modules actifs. Désactiver **Contrôle du ventilateur** rend la main au micrologiciel. Si le bouton **Relancer Steam** apparaît après avoir activé ou désactivé **Correction des commandes doublées**, utilise-le pour appliquer le changement.

<p align="center">
  <a href="docs/screenshots/system-settings.png?raw=true"><img src="docs/screenshots/system-settings.png" alt="Réglages système du Boost CPU, de la protection de la batterie, du ventilateur et des modules" width="27%"></a>
  <a href="docs/screenshots/modules.png?raw=true"><img src="docs/screenshots/modules.png" alt="Sélection des modules et interrupteurs individuels" width="57%"></a>
</p>

- **Manette virtuelle** permet de choisir entre Xbox One Elite, DualSense Edge et Steam Deck. La Xbox One Elite ne dispose pas de gyroscope natif. Avec OGUI, l’extension enregistre le choix global et les profils par jeu d’OGUI peuvent le remplacer. Sans la surcouche, Decky enregistre un choix global distinct et le rétablit à la sortie d’un profil de jeu. Désactive le mode FPS avant de changer de manette.
- **Gyroscope** propose **Gauche**, **Droite** et **Les deux**. L’option **Les deux** rétablit les réglages d’origine du pilote Lenovo. InputPlumber transmet les mouvements à la manette virtuelle. Le plugin réapplique automatiquement le choix global au démarrage.
- **Test gyroscope** apparaît sous la commande DSU dans **Gyroscope** avec Steam Deck et DualSense Edge. L’aperçu 3D et les barres de mouvement affichent les mesures des capteurs physiques sélectionnés.
- Dans **Boutons supplémentaires**, sur la page principale, utilise le curseur à quatre crans pour sélectionner Desktop ou Page sur la manette gauche, ou M1 ou M2 sur la droite. Le menu **Action** affiche l’affectation actuelle du bouton sélectionné. Tu peux choisir F1 à F12, Inser, Fin, Échap, Tab, Entrée, un clic gauche, droit ou central de la souris, ou **Clavier Steam** pour l’ouvrir en jeu. Sélectionne **Par défaut** pour rétablir l’action d’origine. Par défaut, Page ouvre OpenGamepadUI. **Guide + B** permet aussi de l’ouvrir.
- **RGB des joysticks** propose les effets Statique, Pulsation, Chromatique et Arc-en-ciel. Lorsque le gestionnaire LED de Steam est disponible, le plugin synchronise l’effet, la luminosité et, selon l’effet, la couleur et la vitesse avec le menu **Personnalisation** de Steam. Le plugin utilise le pilote `hid-lenovo-go` pour rétablir la luminosité précédente si elle retombe à zéro au réveil.
- **Vibrations** permet de régler l’intensité des vibrations des manettes via le pilote Lenovo. L’interrupteur **Retour haptique du pavé tactile** fonctionne indépendamment. Si les vibrations sont activées, **Tester les vibrations** fait brièvement vibrer la manette physique.
- **Mode souris (FPS)** permet de régler la sensibilité de la manette droite selon les paliers DPI fournis par le pilote Lenovo. Le réglage est commun à tous les jeux et s’applique quand le commutateur physique FPS est activé.
- **Contrôle du ventilateur** propose une vitesse fixe, une courbe commune ou une courbe par mode de puissance du micrologiciel.
- **Correction des commandes doublées** masque automatiquement l’entrée **Generic X-Box pad** de la Legion Go 2 dans Steam. La manette virtuelle sélectionnée reste disponible.

Choisis **Gauche** ou **Droite** pour viser avec une seule manette détachée. Tu peux la faire pivoter plus librement d’une main, et les mouvements de l’autre manette n’affectent pas la visée. Quand les manettes sont attachées et bougent ensemble, choisis **Les deux**.

La désinstallation du plugin dans Decky retire son extension OGUI et rétablit les réglages d’origine des capteurs gyroscopiques. Si les manettes sont éteintes, une tâche temporaire réessaie à leur reconnexion, jusqu’au prochain redémarrage. OGUI conserve le dernier choix global de manette virtuelle.

## Batterie des contrôleurs

En haut du panneau, **Batterie des contrôleurs** affiche un dessin et le niveau de charge de chaque manette détachée et allumée. Le plugin lit les niveaux à l’ouverture du panneau.

## Journal de diagnostic

Le plugin conserve les 80 dernières transitions de la session en mémoire. Pour comprendre un retour au profil global, repère la sortie du jeu (`steam`), la cible attendue (`target.expected`) et sa confirmation par InputPlumber. Une confirmation tardive apparaît sous `target.confirmed_late`. Les temps sont exprimés en millisecondes depuis le chargement du plugin, hors veille. Les compteurs distinguent les signaux reçus des réveils du superviseur, qui peut traiter plusieurs signaux ensemble. Exporte le rapport avant de recharger Decky.

Dans **Réglages système → Sélection des modules**, le bouton **Placer un fichier de log dans Téléchargements** crée un rapport texte à joindre à un ticket GitHub. Il indique les versions du système et des pilotes, la manette virtuelle active, l’état des capteurs gyro, du serveur DSU et du filtre Steam, qui contrôle le ventilateur, ainsi que les messages récents du plugin.

Le début du rapport indique les composants disponibles au moment de l’export (Python système, bibliothèques, interfaces Lenovo, méthodes InputPlumber et contexte Steam). La présence d’un fichier ne garantit pas les droits d’écriture. Le rapport complet peut contenir des identifiants de jeux et des messages d’erreur. Relis-le avant de le transmettre en privé. Aucun envoi automatique.

Pour vérifier une Legion Go 2 sous SteamOS sans installer le plugin, extrais uniquement `diagnostics.py` du ZIP. En mode Bureau, ouvre un terminal dans son dossier et lance `python3 -IB diagnostics.py` sans sudo. Le fichier créé dans Téléchargements contient uniquement le bilan de compatibilité. Certaines interfaces du mode Jeu peuvent être absentes en mode Bureau.

## Serveur Gyro DSU

1. Active **Serveur Gyro DSU** dans Decky puis sélectionne **Installer le serveur DSU** à la première utilisation.
2. Dans les réglages DSU/Cemuhook du jeu ou de l’émulateur, indique l’adresse `127.0.0.1` et le port UDP `26760`.

Le serveur lit le gyro et l’accéléromètre de la manette droite. Le mode natif **Gauche** éteint et grise l’interrupteur DSU. Repasser sur **Droite** ou **Les deux** reprend le réglage DSU enregistré. Decky affiche **Gyro droit indisponible** si le serveur est activé et que le capteur droit ne répond pas.

L’interrupteur est enregistré dans le profil de jeu actif ou dans les réglages globaux. Fermer le jeu rétablit le réglage global. La désinstallation dans Decky arrête le serveur, libère le port UDP et supprime l’exécutable. Le marqueur d’installation disparaît peu après le retrait du dossier du plugin.

Le serveur repose sur [LegionGoGyroDSU](https://github.com/Sooly890/LegionGoGyroDSU) de Sooly. La version dérivée intégrée au plugin fonctionne en lecture seule et a été testée sur les manettes de la Legion Go 2. Ses sources et ses notices de licence se trouvent dans `vendor/gyro-dsu`.

## Masquage du Generic X-Box pad en double

Le filtre passe par la liste des périphériques ignorés par Steam. Les commandes physiques continuent de fonctionner via InputPlumber et la manette virtuelle choisie reste visible dans Steam. Si le filtre est en attente après une installation, une réinstallation ou une mise à jour, sélectionne **Relancer Steam** en haut du plugin. Le bouton lié au filtre disparaît une fois les deux entrées présentes.

Après désinstallation, relance Steam pour retirer les entrées ajoutées par le plugin. Les entrées déjà présentes sont conservées.

## Ventilateur

Le contrôle du ventilateur est désactivé par défaut. Dans **Réglages système**, active **Contrôle du ventilateur**, puis ouvre **Réglages** pour choisir une vitesse fixe, une courbe commune ou une courbe pour chacun des quatre modes de puissance du micrologiciel. Les courbes peuvent fonctionner par paliers ou par interpolation, avec ou sans lissage. Sélectionne **Appliquer** pour enregistrer. Utilise un seul outil de ventilation à la fois.

<p align="center">
  <a href="docs/screenshots/fan-settings.png?raw=true"><img src="docs/screenshots/fan-settings.png" alt="Vitesse du ventilateur, température et extrait de la courbe du mode Performance" width="56%"></a>
</p>

Désactiver l’interrupteur rend le contrôle au micrologiciel. Une tâche temporaire lui rend aussi la main quand Decky arrête le plugin lors d’une désinstallation, d’une mise à jour ou d’un arrêt normal.

## Profils par jeu

La **protection overlay Steam** est intégrée à Legion Go 2 Controller en mode Jeu. Si tu utilises le plugin autonome Steam Overlay Guard, désinstalle-le avant d’activer cette fonction. Active un profil de jeu et choisis DualSense Edge ou Xbox One Elite. Une fois la cible active, l’interrupteur apparaît sous le sélecteur. Il est désactivé par défaut pour chaque jeu. Désactiver la fonction dans **Modules** arrête le relais et conserve tes préférences.

Active cette option si le jeu réagit à la navigation dans le menu Steam ou le menu d’accès rapide quand Steam Input est désactivé. Le plugin ne vérifie ni ne modifie Steam Input. La cible Steam Deck est toujours exclue. L’appui d’ouverture peut encore atteindre le jeu, tout comme une commande en sortie de veille. Le gyroscope reste disponible.

> [!WARNING]
> **Configure tes profils par jeu dans Decky et garde le profil global dans OpenGamepadUI (OGUI).** Un profil de manette propre à un jeu dans OGUI peut prendre le dessus sur la manette virtuelle et les boutons choisis dans le plugin.
>
> En mode Jeu, OGUI enregistre automatiquement les modifications quand tu quittes ses réglages de manette. Même si la surcouche affiche le jeu en cours, changer de manette peut modifier le réglage global. Pour limiter ce changement au jeu en cours, active **Utiliser un profil de jeu** dans Decky.

Depuis Steam, lance un jeu Steam ou un raccourci non-Steam et active **Utiliser un profil de jeu**. La première activation reprend les réglages actuels. Les changements de manette virtuelle, de gyro, d’activation du DSU et de boutons supplémentaires sont immédiatement enregistrés pour ce jeu. Désactiver l’interrupteur ou fermer le jeu rétablit les réglages globaux. Un profil désactivé conserve ses réglages pour la prochaine activation. Les réglages RGB, de ventilation et de protection de la batterie restent globaux.

Lorsque plusieurs jeux sont ouverts, le plugin applique les réglages globaux et suspend l’édition jusqu’à ce qu’il ne reste qu’un seul jeu. Les profils de manette fonctionnent avec ou sans OGUI.

La section **Vibrations** présente les mêmes commandes pour les réglages globaux et pour les profils par jeu. Quand un profil est actif, chaque changement est enregistré immédiatement pour ce jeu. Le profil suit les réglages globaux tant que tu ne les personnalises pas pour ce jeu. Les réglages globaux de vibration modifiés dans Decky sont réappliqués au démarrage.

À la fermeture du jeu, les manettes peuvent vibrer brièvement lorsque le plugin rétablit les réglages globaux de vibration s’ils diffèrent de ceux du profil du jeu.

## Boost CPU

L’interrupteur **Désactiver le Boost CPU** se trouve dans **Réglages système** et est désactivé par défaut. Il enregistre le réglage global en dehors d’un profil de jeu, ou le choix du jeu lorsque son profil est actif. Le réglage global reprend à la fermeture du jeu et est réappliqué au démarrage.

Avec OGUI actif, le Boost CPU nécessite l’extension OpenGamepadUI **0.1.12**. Après son installation ou sa mise à jour, sélectionne **Relancer Steam** lorsque le bouton apparaît. L’extension applique les changements de Boost sans réappliquer le TDP, le SMT ou le nombre de cœurs actifs.

Sans OGUI, Decky utilise le réglage de Boost de Linux (CPUFreq) lorsqu’il est disponible. Il vérifie chaque changement et contrôle à nouveau le Boost en sortie de veille. Il rétablit l’état précédent quand la dernière consigne prend fin ou quand tu désactives le module.

Si un autre outil gère le Boost, désactive **Gestion du Boost CPU** dans **Réglages système → Sélection des modules** pour retirer les consignes globales et par jeu. Decky conserve tes préférences pour la réactivation et l’extension reste disponible pour la sélection de la manette virtuelle.

## Protection de la batterie

Sur une Legion Go 2 équipée d’un pilote Lenovo compatible, ouvre **Réglages système → Protection de la batterie**. L’interrupteur active le mode de conservation du micrologiciel. Lors du test, la charge s’est arrêtée à 80 % avec le chargeur branché. Si tu branches le chargeur près de 80 %, la batterie peut rester en attente jusqu’à ce que sa charge baisse davantage.

Désactive l’interrupteur pour reprendre la charge standard au-delà de 80 %. Le réglage est global et sa persistance a été vérifiée après un redémarrage. Le micrologiciel conserve le mode choisi en cas de désinstallation du plugin.

## Compatibilité et retours

Le plugin a été testé sur une Lenovo Legion Go 2 sous Bazzite avec InputPlumber 0.84, Decky 3.3.1 et OpenGamepadUI 0.46.1. Il utilise les droits root de Decky pour configurer les capteurs de mouvement physiques via le pilote HID Lenovo et appliquer les affectations de boutons via InputPlumber.

Pour signaler un problème ou proposer une amélioration, [ouvre un ticket sur GitHub](../../issues/new/choose). Pour un problème de gyroscope, précise la manette virtuelle, la source du gyro, si les manettes étaient attachées ou détachées et le réglage Steam Input du jeu.

## Crédits

Le code de ce plugin a été écrit par OpenAI Codex. Fing3rSalad a défini les fonctionnalités, guidé le développement, testé le plugin sur sa Legion Go 2 et maintient ce dépôt.

Le contrôle du ventilateur reprend du code GPLv3 de [LeGo2 Fan Control](https://github.com/Rodpad/LeGo2-Fan-Control), créé par Luke Cama (Rodpad), et du [fork de codingadventures](https://github.com/codingadventures/LeGo2-Fan-Control/tree/fe4c2023287856720f0c6c57dd73e866c7292a32). Undervoltologist a contribué à la rétro-ingénierie du contrôleur embarqué. Cette intégration adapte le cycle de vie, la détection du réveil et la protection thermique.

La gestion du RGB des joysticks en sortie de veille est adaptée de [LegionGo2Companion](https://github.com/Rayekkk/LegionGo2Companion), qui crédite [HueSync](https://github.com/honjow/HueSync) pour son implémentation RGB. Les notices figurent dans [LICENSE.LEGIONGO2COMPANION](licenses/LICENSE.LEGIONGO2COMPANION) et [LICENSE.HUESYNC](licenses/LICENSE.HUESYNC).

Le plugin combiné est distribué sous [GPLv3](LICENSE). Le dossier [`licenses/`](licenses/) contient la [notice MIT d’origine](licenses/LICENSE.MIT) et les notices des composants tiers. Le ZIP d’installation inclut ces notices, les sources correspondantes et les scripts de compilation.

Le test de retour de force est adapté de [LegionGo2Companion](https://github.com/Rayekkk/LegionGo2Companion/blob/402bc13ca2427c87b9ec77547c43fab13a363580/vibration_backend.py) de Rayek. Le code de vibration d’origine crédite piyush-tyagi-13 et M4ttiA. Les notices figurent dans [LICENSE.LEGIONGO2COMPANION](licenses/LICENSE.LEGIONGO2COMPANION) et [LICENSE.VIBRATION-MIT](licenses/LICENSE.VIBRATION-MIT).

## Compilation

```sh
npm ci --legacy-peer-deps
npm run build
python3 package_release.py
```

Les sources Python se trouvent dans [`backend/`](backend/). Le ZIP d’installation apparaît dans `build/` et place `main.py` et les autres modules du même dossier à la racine du plugin pour Decky.

Le décodeur du gyroscope utilise les décalages HID documentés par [LegionGo2Companion](https://github.com/Rayekkk/LegionGo2Companion).
