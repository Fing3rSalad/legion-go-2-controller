![Legion Go 2 Controller — Plugin Decky pour Bazzite](docs/legion-go-2-controller-banner.svg)

[![Téléchargements sur GitHub (dernière version)](https://img.shields.io/github/downloads/Fing3rSalad/legion-go-2-controller/latest/total?label=T%C3%A9l%C3%A9chargements%20%28derni%C3%A8re%20version%29&logo=github)](https://github.com/Fing3rSalad/legion-go-2-controller/releases/latest)

Plugin Decky indépendant pour la Legion Go 2 sous Bazzite, accessible depuis le menu d’accès rapide de Steam.

> [!WARNING]
> **InputPlumber 0.86.0 sous Bazzite peut inverser le lacet avec la manette virtuelle Steam Deck (`deck-uhid`).**
>
> - Choisis **DualSense Edge** dans Legion Go 2 Controller pour conserver les réglages gyro par défaut de Steam Input.
> - Pour garder la cible Steam Deck, ouvre les réglages **Steam Input → Gyroscope** du jeu concerné. Active **Inverser X** et règle l’**influence du roulis** sur **−100 %**. Ce contournement s’enregistre par jeu.
>
> **Le gyro DSU continue de fonctionner normalement.** Une capture synchronisée pointe vers la conversion du gyro en mouvement de stick dans Steam Input. Le rapport HID indique le sens de lacet attendu, tandis que le stick droit virtuel bouge dans le sens opposé. [Signalement à Valve pour Steam Input (#14040)](https://github.com/ValveSoftware/steam-for-linux/issues/14040) · [Signalement à InputPlumber (#844)](https://github.com/ShadowBlip/InputPlumber/issues/844)

<p>
  <a href="docs/screenshots/controller-and-gyro.jpg"><img src="docs/screenshots/controller-and-gyro.jpg" alt="Panneau Decky avec les réglages de la manette virtuelle, du gyroscope et du DSU" width="44%"></a>
  <a href="docs/screenshots/system-settings.jpg"><img src="docs/screenshots/system-settings.jpg" alt="Réglages système avec le Boost CPU, la limite de charge à 80 %, le ventilateur et les modules" width="44%"></a>
</p>

<details>
<summary>Plus de captures d’écran</summary>

<p>
  <a href="docs/screenshots/additional-buttons.jpg"><img src="docs/screenshots/additional-buttons.jpg" alt="Affectations des boutons supplémentaires et les deux menus de réglages repliés" width="30%"></a>
  <a href="docs/screenshots/vibration-and-fps.jpg"><img src="docs/screenshots/vibration-and-fps.jpg" alt="Vibrations, retour haptique du pavé tactile et sensibilité du mode souris FPS" width="30%"></a>
  <a href="docs/screenshots/joystick-rgb.jpg"><img src="docs/screenshots/joystick-rgb.jpg" alt="Réglages de l’effet, de la couleur et de la luminosité des joysticks" width="30%"></a>
</p>

<p>
  <a href="docs/screenshots/gyro-tester.jpg"><img src="docs/screenshots/gyro-tester.jpg" alt="Aperçu 3D en direct du testeur gyro montrant une Legion Go 2 inclinée" width="90%"></a>
</p>

</details>

## Fonctionnalités

| Fonction | Ce qu’elle permet |
| :--- | :--- |
| **[Manette virtuelle](#choix-de-la-manette-virtuelle)** | Basculer entre Xbox One Elite, DualSense Edge et Steam Deck via l’extension OpenGamepadUI facultative. |
| **[Boost CPU](#boost-cpu)** | Désactiver le Boost CPU globalement ou le régler par jeu via l’extension OpenGamepadUI. |
| **[Protection de la batterie](#protection-de-la-batterie)** | Limiter la charge à 80 % grâce au mode de conservation Lenovo de la Legion Go 2. |
| **[Réglages et test du gyroscope](#installation)** | Choisir Gauche, Droite ou Les deux. Tester les mouvements dans un aperçu 3D avec Steam Deck ou DualSense Edge. |
| **[Boutons supplémentaires](#boutons-supplémentaires)** | Sélectionner Desktop, Page, M1 ou M2 sur un curseur à quatre crans et choisir son action. |
| **[Vibrations](#vibrations)** | Régler et tester les vibrations des manettes et activer séparément le retour haptique du pavé tactile. |
| **[Serveur Gyro DSU](#serveur-gyro-dsu)** | Transmettre le gyro de la Legion Go 2 aux jeux et émulateurs compatibles DSU/Cemuhook. |
| **[Mode souris (FPS)](#mode-souris-fps)** | Régler la sensibilité de la manette droite à 500, 800, 1 200 ou 1 800 DPI. |
| **[RGB des joysticks](#rgb-des-joysticks)** | Régler l’effet, la luminosité et, selon l’effet, la couleur et la vitesse. Synchronisation avec la personnalisation Steam lorsqu’elle est disponible. |
| **[Ventilation](#ventilateur)** | Legion Go 2 uniquement. Choisir une vitesse fixe, une courbe commune ou une courbe par mode de puissance du micrologiciel. |
| **[Correction des commandes doublées](#masquage-du-generic-x-box-pad-en-double)** | Masquer le **Generic X-Box pad** en double dans Steam pour éviter les commandes doublées et les joueurs fantômes en multijoueur local. |
| **[Profils par jeu](#profils-par-jeu)** | Enregistrer la manette virtuelle, la source du gyro, le serveur DSU, les boutons, les vibrations et les réglages CPU par jeu. Les réglages globaux reviennent à la fermeture du jeu. |
| **[Batterie des contrôleurs](#batterie-des-contrôleurs)** | Voir le niveau de charge de chaque manette détachée à l’ouverture du panneau. |
| **[Journal de diagnostic](#journal-de-diagnostic)** | Enregistrer un rapport directement dans Téléchargements depuis Modules. |

### Visée au gyro dans Steam Input

Dans la configuration de la manette du jeu, règle l’axe horizontal du gyro selon ta prise en main.

- **Lacet + Roulis** quand les manettes bougent ensemble, fixées à la console ou réunies par un adaptateur en plastique.
- **Roulis seul** en mode séparé (*split*), avec une manette dans chaque main comme des Joy-Con.

Ces réglages ont été testés dans **Roboquest** sur Legion Go 2. Decky sélectionne les capteurs actifs et Steam Input règle l’effet de leurs mouvements sur la visée.

L’interface suit la langue de Steam. Le français, l’anglais, l’allemand et l’espagnol sont disponibles. Les autres langues utilisent l’anglais.

## Prérequis

- **Lenovo Legion Go 2** sous **Bazzite**.
- **Support expérimental** de la **Lenovo Legion Go 1** sous **Bazzite** avec des **manettes de Legion Go 2**. Le contrôle du ventilateur et la protection de la batterie sont disponibles sur la Legion Go 2.
- **Decky Loader** et la configuration **InputPlumber** de Bazzite.
- **OpenGamepadUI (OGUI)** pour changer de manette virtuelle. Installe l’extension OGUI facultative du plugin pour effectuer ce changement depuis Decky.

Le plugin est conçu pour Bazzite avec OpenGamepadUI. SteamOS, CachyOS et les autres distributions ne sont pas pris en charge. Certaines fonctions peuvent y être indisponibles.

## Installation

L’extension OpenGamepadUI facultative permet de choisir la manette virtuelle et de gérer le Boost CPU. Elle est retirée lors de la désinstallation de Legion Go 2 Controller dans Decky.

Pour migrer depuis **Legion Go 2 Gyro Selector**, désinstaller l’ancien nom dans Decky, puis installer le ZIP **Legion Go 2 Controller**. Le ZIP utilise le même dossier de réglages. Si l’extension OGUI a été retirée pendant la transition, utiliser **Installer l’extension OGUI** puis **Relancer Steam**.

1. Dans le mode Jeu de Steam, ouvrir Decky Loader.
2. Dans les paramètres Decky, activer le mode développeur puis ouvrir l'onglet Développeur.
3. Choisir Install Plugin from ZIP puis sélectionner l'archive entière (ne pas décompresser).
4. Ouvrir Legion Go 2 Controller dans Decky. Le curseur propose Gauche, Droite et Les deux.
5. Avec une cible Steam Deck ou DualSense Edge, sélectionner **Test gyroscope** sous la commande DSU, dans **Gyroscope** pour ouvrir l’aperçu 3D. L’animation et les trois barres affichent les mesures des capteurs physiques sélectionnés. Le réglage **Les deux** rétablit l’état d’origine des capteurs.

Le plugin sélectionne les capteurs via le pilote HID Lenovo. InputPlumber continue de transmettre le mouvement à la manette virtuelle. Le choix global est réappliqué automatiquement au démarrage et le plugin attend le retour des manettes après une déconnexion.

Choisis **Gauche** ou **Droite** pour viser avec une seule manette détachée. Tu peux la faire pivoter plus librement d’une main, et les mouvements de l’autre manette n’affectent pas la visée. Quand les deux manettes sont attachées et bougent ensemble, choisis **Les deux**.

## Menu d’accès rapide

Par défaut, ouvre **Legion Go 2 Controller** dans l’onglet **Decky** du menu d’accès rapide de Steam. Pour lui donner son propre onglet, installe Quick Tab et épingle **Legion Go 2 Controller** depuis sa liste de plugins installés. [Quick Tab sur GitHub](https://github.com/moi952/decky-quick-tab)

La page principale donne accès à la manette virtuelle, au gyroscope, au DSU et aux affectations des boutons supplémentaires. Déplie **Réglages des contrôleurs** pour accéder aux vibrations, au mode souris (FPS) et au RGB. Déplie **Réglages système** pour accéder au Boost CPU, à la protection de la batterie, au ventilateur et à la sélection des modules.

Le bouton **Réglages système → Sélection des modules** permet de masquer et de désactiver des modules. Les réglages sont conservés pour une réactivation. Désactiver **Profils par jeu** rétablit immédiatement les réglages globaux des modules actifs. Désactiver **Contrôle du ventilateur** rend la main au micrologiciel. Après avoir changé **Correction des commandes doublées**, utilise **Relancer Steam** si le bouton apparaît.

## Profils par jeu

> [!WARNING]
> **Configure tes profils par jeu dans Decky et garde le profil global dans OpenGamepadUI (OGUI).** Un profil de manette propre à un jeu dans OGUI peut prendre le dessus sur la manette virtuelle et les boutons choisis dans le plugin.
>
> En mode Jeu, OGUI enregistre automatiquement les modifications quand tu quittes ses réglages de manette. Même si l’overlay affiche le jeu en cours, changer de manette peut modifier le réglage global. Pour limiter ce changement au jeu en cours, active **Utiliser un profil de jeu** dans Decky.

Lancer un jeu Steam ou un raccourci non-Steam depuis Steam et activer **Utiliser un profil de jeu**. La première activation reprend les réglages actuels. Les changements de manette virtuelle, de gyro, d’activation du DSU et de boutons supplémentaires sont immédiatement enregistrés pour ce jeu. Désactiver l’interrupteur ou fermer le jeu rétablit les réglages globaux. Un profil désactivé conserve ses réglages pour la prochaine activation. Les réglages RGB, de ventilation et de protection de la batterie restent globaux.

Lorsque plusieurs jeux sont ouverts, le plugin applique les réglages globaux et suspend l’édition jusqu’à ce qu’il ne reste qu’un seul jeu.

La section **Vibrations** présente les mêmes commandes pour les réglages globaux et pour les profils par jeu. Quand un profil est actif, chaque changement est enregistré immédiatement pour ce jeu. Le profil suit les réglages globaux tant que tu ne les personnalises pas pour ce jeu. Les réglages globaux modifiés dans Decky sont réappliqués au démarrage.

À la fermeture du jeu, les manettes peuvent vibrer brièvement lorsque le plugin rétablit les réglages globaux de vibration s’ils diffèrent de ceux du profil du jeu.

## Boost CPU

L’interrupteur **Désactiver le Boost CPU** se trouve dans **Réglages système** et est désactivé par défaut. Il enregistre le réglage global en dehors d’un profil de jeu, ou le choix du jeu lorsque son profil est actif. Le réglage global reprend à la fermeture du jeu et est réappliqué au démarrage.

Le Boost CPU nécessite l’extension OpenGamepadUI **0.1.12**. Après son installation ou sa mise à jour, sélectionne **Relancer Steam** lorsque le bouton apparaît. L’extension applique les changements de Boost sans réappliquer le TDP, le SMT ou le nombre de cœurs actifs.

Si un autre outil gère le Boost, désactive **Gestion du Boost CPU** dans **Réglages système → Sélection des modules** pour retirer les consignes globales et par jeu. Decky conserve tes préférences pour la réactivation et l’extension reste disponible pour la sélection de la manette virtuelle.

## Batterie des contrôleurs

En haut du panneau, **Batterie des contrôleurs** affiche un dessin et le niveau de charge de chaque manette détachée et allumée. Le plugin lit les niveaux à l’ouverture du panneau.

## Journal de diagnostic

Dans **Réglages système → Sélection des modules**, le bouton **Placer un fichier de log dans Téléchargements** crée un rapport texte à joindre à un ticket GitHub. Il indique les versions du système et des pilotes, la manette virtuelle active, l’état des capteurs gyro, du serveur DSU et du filtre Steam, qui contrôle le ventilateur, ainsi que les messages récents du plugin.

Le rapport conserve les 80 dernières transitions de la session en mémoire. Pour comprendre un retour au profil global, repère la sortie du jeu (`steam`), la cible attendue (`target.expected`) et sa confirmation par InputPlumber. Une confirmation tardive apparaît sous `target.confirmed_late`. Les temps sont exprimés en millisecondes depuis le chargement du plugin, hors veille. Les compteurs distinguent les signaux reçus des réveils du superviseur, qui peut traiter plusieurs signaux ensemble. Exporte le rapport avant de recharger Decky.

## Boutons supplémentaires

Dans **Boutons supplémentaires**, sur la page principale, utilise le curseur à quatre crans pour sélectionner Desktop ou Page sur la manette gauche, ou M1 ou M2 sur la droite. Le menu **Action** affiche l’affectation actuelle du bouton sélectionné. Tu peux choisir F1 à F12, Inser, Fin, Échap, Tab, Entrée, un clic gauche, droit ou milieu, ou **Clavier Steam** pour l’ouvrir en jeu. Sélectionne **Par défaut** pour rétablir l’action d’origine. Par défaut, Page ouvre OpenGamepadUI. **Guide + B** permet aussi de l’ouvrir. Les choix sont conservés au redémarrage.
Le plugin utilise les droits root de Decky pour régler les capteurs via le pilote HID Lenovo et appliquer les affectations de boutons via InputPlumber. Les réglages s’appliquent à l’exécution.

## Vibrations

Choisis l’intensité des vibrations des manettes dans la section **Vibrations**. **Tester les vibrations** envoie un effet bref si les vibrations sont activées. L’interrupteur **Retour haptique du pavé tactile** agit séparément sur le pavé.

## Serveur Gyro DSU

1. Active **Serveur Gyro DSU** dans Decky puis sélectionne **Installer le serveur DSU** à la première utilisation.
2. Dans les réglages DSU/Cemuhook du jeu ou de l’émulateur, indique l’adresse `127.0.0.1` et le port UDP `26760`.

Le serveur lit le gyro et l’accéléromètre de la manette droite. Le mode natif **Gauche** éteint et grise l’interrupteur DSU. Repasser sur **Droite** ou **Les deux** reprend le réglage DSU enregistré. Decky affiche **Gyro droit indisponible** si le serveur est activé et que le capteur droit ne répond pas.

L’interrupteur est enregistré dans le profil de jeu actif ou dans les réglages globaux. Fermer le jeu rétablit le réglage global. La désinstallation dans Decky arrête le serveur, libère le port UDP et supprime l’exécutable. Le marqueur d’installation disparaît peu après le retrait du dossier du plugin.

Le serveur est basé sur [LegionGoGyroDSU](https://github.com/Sooly890/LegionGoGyroDSU) de Sooly.
Les sources du fork en lecture seule et les licences sont incluses dans `vendor/gyro-dsu`.

## Mode souris (FPS)

Le menu **Sensibilité** propose les paliers DPI fournis par le pilote Lenovo. Le réglage est commun à tous les jeux et s’applique quand le commutateur FPS de la manette droite est activé.

## RGB des joysticks

La section propose les effets Statique, Pulsation, Chromatique et Arc-en-ciel. Elle partage l’effet, la luminosité et, selon l’effet, la couleur et la vitesse avec le menu **Personnalisation** de Steam lorsque son gestionnaire LED est disponible. Le plugin utilise le pilote `hid-lenovo-go` pour rétablir la luminosité précédente si elle retombe à zéro au réveil.

La détection de sortie de veille est adaptée de [LegionGo2Companion](https://github.com/Rayekkk/LegionGo2Companion), qui crédite [HueSync](https://github.com/honjow/HueSync) pour son implémentation RGB. Les notices figurent dans [LICENSE.LEGIONGO2COMPANION](licenses/LICENSE.LEGIONGO2COMPANION) et [LICENSE.HUESYNC](licenses/LICENSE.HUESYNC).

## Choix de la manette virtuelle

La section **Manette virtuelle** affiche la cible exposée par InputPlumber. Appuie sur **Installer l’extension OGUI**, puis sur **Relancer Steam**. Confirme pour fermer Steam et les jeux ouverts. Steam revient ensuite en mode Jeu. Lorsque l’extension répond, le curseur permet de choisir Xbox One Elite, DualSense Edge ou Steam Deck. OpenGamepadUI enregistre ce choix global et conserve les préférences propres à chaque jeu. Utilise OpenGamepadUI pour choisir d’autres types ou pour désactiver ou désinstaller l’extension.

La désinstallation de Legion Go 2 Controller retire l’extension et rétablit l’état d’origine des capteurs. Si les manettes sont éteintes, une tâche temporaire attend leur reconnexion pendant le démarrage en cours. OpenGamepadUI conserve la dernière manette virtuelle globale.

La cible Xbox One Elite ne transmet pas de mouvement gyro. Le choix des capteurs est conservé et s’applique de nouveau avec Steam Deck ou DualSense Edge.

## Masquage du Generic X-Box pad en double

Le filtre passe par la liste des périphériques ignorés par Steam. Les commandes physiques continuent de fonctionner via InputPlumber et la manette virtuelle choisie reste visible dans Steam. Si le filtre est en attente après une installation, une réinstallation ou une mise à jour, sélectionne **Relancer Steam** en haut du plugin. Le bouton lié au filtre disparaît une fois les deux entrées présentes.

Après désinstallation, relance Steam pour retirer les entrées ajoutées par le plugin. Les entrées déjà présentes sont conservées.

## Ventilateur

Le contrôle du ventilateur est désactivé par défaut. Dans **Réglages système**, active **Contrôle du ventilateur**, puis ouvre **Réglages** pour choisir une vitesse fixe, une courbe commune ou une courbe pour chacun des quatre modes de puissance du micrologiciel. Les courbes peuvent fonctionner par paliers ou par interpolation, avec ou sans lissage. Sélectionne **Appliquer** pour enregistrer. Utilise un seul outil de ventilation à la fois.

Désactiver l’interrupteur rend le contrôle au micrologiciel. Une tâche temporaire lui rend aussi la main quand Decky arrête le plugin lors d’une désinstallation, d’une mise à jour ou d’un arrêt normal.

## Protection de la batterie

Sur une Legion Go 2 équipée d’un pilote Lenovo compatible, ouvre **Réglages système → Protection de la batterie**. L’interrupteur active le mode de conservation du micrologiciel. Lors du test, la charge s’est arrêtée à 80 % avec le chargeur branché. Si tu branches le chargeur près de 80 %, la batterie peut rester en attente jusqu’à ce que sa charge baisse davantage.

Désactive l’interrupteur pour reprendre la charge standard au-delà de 80 %. Le réglage est global et sa persistance a été vérifiée après un redémarrage. Le micrologiciel conserve le mode choisi en cas de désinstallation du plugin.

## Dépannage

Le plugin ne remplace pas un profil Steam Input, et il nécessite une cible virtuelle exposant le gyro. En mode Bureau, si InputPlumber a sélectionné une cible Xbox à la place du contrôleur Steam Deck, restaurer deck-uhid d'abord. Tester avec Steam Input pour deck-uhid, ou sans Steam Input pour la DualSense Edge. Le serveur DSU n'est pas nécessaire; si un service DSU tourne indépendamment, ce plugin n'est pas prévu pour modifier ses données.

## Crédits

Le code de ce plugin a été écrit par OpenAI Codex. Fing3rSalad a défini les fonctionnalités, guidé le développement, testé le plugin sur sa Legion Go 2 et maintient ce dépôt.

Le moteur reprend du code GPLv3 de [LeGo2 Fan Control](https://github.com/Rodpad/LeGo2-Fan-Control), créé par Luke Cama (Rodpad), et du [fork de codingadventures](https://github.com/codingadventures/LeGo2-Fan-Control/tree/fe4c2023287856720f0c6c57dd73e866c7292a32). Undervoltologist a contribué à la rétro-ingénierie du contrôleur embarqué. Cette intégration adapte le cycle de vie, la détection du réveil et la protection thermique.

Le plugin combiné est distribué sous [GPLv3](LICENSE). Le dossier [`licenses/`](licenses/) contient la [notice MIT d’origine](licenses/LICENSE.MIT) et les notices des composants tiers. Le ZIP d’installation inclut ces notices, les sources correspondantes et les scripts de compilation.

## Construction

```sh
npm ci --legacy-peer-deps
npm run build
python3 package_release.py
```

Les sources Python se trouvent dans [`backend/`](backend/). Le ZIP d’installation apparaît dans `build/` et place `main.py` et les modules Python à la racine du plugin pour Decky.

Le testeur du gyro utilise les offsets HID documentés par [LegionGo2Companion](https://github.com/Rayekkk/LegionGo2Companion).
