# Méthodologie

Cette page explique comment le site trouve des propos, comment il les classe et ce qu’il ne peut pas dire. C’est une
version de travail : elle sera complétée avant l’ouverture du site au public, avec les mesures de qualité.

## Ce que fait le site {#principe}

Vous choisissez une personnalité publique et vous écrivez une hypothèse, par exemple « elle soutient telle mesure ».
Le site cherche, dans les propos publics de cette personne, les passages qui portent sur cette hypothèse. Il les
range en deux colonnes, « pour » et « contre », et montre à part les passages nuancés.

Trois règles ne souffrent aucune exception :

- **Des propos, mot pour mot.** Un passage est toujours ce que la personne a dit ou écrit elle-même. La reformulation
  d’un journaliste n’est jamais présentée comme une citation.
- **Toujours une source.** Chaque passage renvoie au document d’origine. Un propos sans source n’entre pas dans la base.
- **La langue d’origine.** Un propos est montré dans la langue où il a été tenu.

Le site ne dit pas ce qu’une personne pense. Il montre ce qu’elle a dit, où et quand.

## D’où viennent les propos {#sources}

Aujourd’hui, une seule source est couverte : les comptes rendus des séances publiques de l’Assemblée nationale
depuis juin 2017 (15ᵉ, 16ᵉ et 17ᵉ législatures), publiés en données ouvertes par l’Assemblée. Seules les personnes que
le site présente sont suivies : celles de notre registre, et celles qu’une personne de la modération a ajoutées
(voir « Les personnes proposées »).

Dans un compte rendu, une prise de parole est la suite des paragraphes d’un même orateur sur un même point. Nous
retirons les indications du compte rendu qui ne sont pas des paroles (applaudissements, mouvements de séance). Les
interventions de la présidence de séance et les interruptions ne sont pas reprises.

Une personne qui ne siège pas à l’Assemblée, ou qui s’exprime surtout ailleurs (presse, radio, réseaux sociaux),
aura donc peu de passages, ou aucun. « Aucun passage trouvé » veut dire « rien dans les sources couvertes », pas
« elle n’a rien dit ».

Des contributeurs inscrits peuvent aussi proposer un propos tiré d’une autre page publique, ou un tweet. Il n’est
publié qu’après les vérifications décrites plus bas ([Les propos proposés par les contributeurs](#contributions),
[Les tweets](#tweets)). Un compte d’import peut envoyer tout un jeu de propos en un fichier ; le jeu n’est publié
qu’après la vérification d’un échantillon et la décision d’une personne de l’équipe ([Les jeux de propos envoyés en
un fichier](#jeux)).

## Comment les passages sont trouvés {#recherche}

Chaque prise de parole est découpée en passages de quelques phrases. Pour une hypothèse, la recherche combine deux
méthodes : les mots de l’hypothèse (recherche en texte intégral, en français) et le sens de l’hypothèse (comparaison
de vecteurs calculés par un modèle). Les deux classements sont fusionnés.

Les interventions très courtes sont écartées : une phrase isolée se lit mal sans ce qui l’entoure. Seuls les
premiers passages trouvés sont examinés ; leur nombre et les modèles utilisés figurent dans l’encadré « Méthode en
service » de cette page.

## Comment un passage est classé {#classement}

Un modèle d’inférence en langue naturelle (NLI), installé sur le serveur du site, lit chaque passage puis
l’hypothèse. Il ne connaît ni la personne ni l’actualité : il compare deux textes et estime trois probabilités,
celle que le passage implique l’hypothèse, celle qu’il la contredise, et celle qu’il n’en dise rien. Le passage
reçoit alors une étiquette :

- **hors sujet** : le passage ne dit rien de l’hypothèse (cette dernière probabilité atteint la moitié). Ces
  passages ne sont pas affichés, mais ils sont comptés ;
- **pour** : l’implication l’emporte nettement sur la contradiction ;
- **contre** : la contradiction l’emporte nettement sur l’implication ;
- **nuancé** : aucune des deux ne l’emporte nettement.

« Nettement » veut dire un écart d’au moins 20 points de probabilité. Ces deux seuils figurent dans l’encadré
« Méthode en service », avec le nom exact du modèle. Le niveau de confiance d’un passage « pour » ou « contre » est
la probabilité qui l’a classé ; quand l’encadré indique un seuil de confiance, un passage « pour » ou « contre »
sous ce seuil est montré comme « nuancé ».

Ce que ce modèle ne fait pas :

- il lit le passage seul, sans ce qui l’entoure dans la source : une réponse à une question, un avis sur un
  amendement ou une ironie peuvent lui échapper ;
- il ne désigne pas la phrase sur laquelle il s’appuie : c’est le passage entier qui est surligné ;
- il ne signale pas les cas où il se trompe plus souvent (propos rapportés, conditionnel, question, négation) ;
- il range rarement un passage dans « nuancé » : sur un premier jeu d’essai de 32 exemples écrits pour le tester,
  il ne l’a jamais fait ;
- il range parfois dans « hors sujet » un passage qui prend pourtant position : sur ce même jeu d’essai, c’est son
  erreur la plus fréquente.

Sa qualité n’est pas encore mesurée sur des exemples annotés par des personnes (voir
[Mesures de qualité](#mesures)).

**Ce classement est automatique et peut se tromper.** Lisez le passage et son contexte avant d’en tirer quoi que ce
soit. Le bouton « Ce classement me semble faux » nous signale une erreur.

## Comment la conclusion est calculée {#conclusion}

La conclusion (par exemple « 75 % pour, 9 passages sur 12 ») est calculée par le code à partir des étiquettes des
passages affichés. Elle n’est jamais rédigée par un modèle de langue.

- Seuls les passages classés « pour » ou « contre » comptent. Les passages nuancés ne comptent pas.
- Le côté majoritaire est celui qui a le plus de passages. Sa part est son nombre de passages divisé par le total
  des passages « pour » et « contre », en pourcentage entier (une demie est arrondie vers le haut).
- À égalité, la part est de 50 % et aucun côté n’est retenu.
- En dessous de trois passages « pour » ou « contre », aucune conclusion n’est donnée.

Ce pourcentage décrit les passages trouvés, pas la personne. Dix passages « pour » sur un même débat pèsent autant
que dix passages répartis sur dix ans.

## Pas de synthèse pour l’instant {#synthese}

Le site n’écrit pas de synthèse : il montre les passages, leur classement et la conclusion chiffrée. Une synthèse
rédigée par un modèle de langue viendra plus tard. Elle sera contrôlée par le code avant d’être montrée :

- chaque phrase renverra aux passages sur lesquels elle repose ;
- tout texte entre guillemets devra se trouver, mot pour mot, dans un passage cité par la même phrase ;
- aucun chiffre ne sera accepté hors d’une citation.

Une synthèse qui ne passera pas ces contrôles ne sera pas affichée. Les colonnes de passages resteront, elles,
toujours visibles.

## Les niveaux de vérification {#verification}

Chaque propos porte un niveau de vérification. C’est une information sur le contrôle de la source, pas un jugement
sur le propos.

- **Source officielle** : le propos vient du document officiel d’une institution (compte rendu d’une assemblée,
  texte publié par une administration).
- **Citation vérifiée automatiquement** : la citation a été retrouvée dans la source, la source est archivée et son
  éditeur est connu (pour un tweet : son auteur est un compte de la personne que nous avons vérifié).
- **Citation retrouvée, source non évaluée** : la citation a été retrouvée dans la source, mais son éditeur n’est pas
  évalué.
- **Vérifiée par un relecteur** : une personne a comparé le propos à sa source.
- **Vérifiée sur un échantillon** : le propos vient d’un jeu de propos qu’un contributeur a envoyé en un fichier.
  Une partie des lignes du jeu, tirée au hasard, a été cherchée dans ses sources, puis une personne de l’équipe a
  accepté le jeu entier. Ce propos-ci n’a pas forcément été comparé à sa source lui-même.
- **Non vérifiable** : la source n’a pas pu être lue automatiquement. Ces propos sont écartés de la recherche, sauf
  demande explicite.

Un propos que le contrôle automatique contredit (citation absente de sa source) n’est jamais publié. Les propos
des comptes rendus officiels ont le niveau « Source officielle » ; ceux que proposent des contributeurs suivent les
règles de la section suivante.

## Les propos proposés par les contributeurs {#contributions}

Une personne inscrite peut proposer les mots d’une personnalité suivie, avec leur langue, leur date si elle la
connaît, et l’adresse de la page où ils se trouvent. Le formulaire n’accepte aucun fichier (un jeu de propos déjà
préparé passe par un fichier d’entrées, voir [plus bas](#jeux)). Avant toute publication, un programme vérifie la
proposition :

- il lit la page de la source, en respectant les règles d’accès du site (robots.txt). Une vidéo ou un
  enregistrement sonore n’est jamais téléchargé, et aucune transcription automatique n’est encore en service : une
  personne l’écoutera au moment indiqué. L’adresse d’une vidéo ou d’un son (YouTube, Dailymotion, SoundCloud…)
  proposée comme un texte est refusée : sa page n’est jamais lue. Un tweet est lu autrement (voir
  [Les tweets](#tweets)) ;
- il cherche les mots proposés dans l’article : les mêmes mots, dans le même ordre, dans un seul passage entre
  guillemets (dans un texte officiel, où tout est de la personne, les guillemets ne sont pas demandés). Une
  négation, un nombre ou un signe changé suffit : les mots ne sont pas retrouvés. Aucun score de ressemblance ne
  suffit à publier ;
- quand les mots sont retrouvés, c’est **le texte de la page** qui est publié, pas celui tapé par le
  contributeur ;
- il garde une copie privée de la page, pour qu’une personne puisse la relire. Cette copie n’est jamais montrée ;
  la page [Confidentialité](/confidentialite#durees) dit combien de temps elle est gardée ;
- il vérifie que les mêmes mots ne sont pas déjà publiés pour la même personne et la même source.

Ce qu’il en résulte :

- **Publié** : les mots sont retrouvés. Le propos porte le niveau « Citation vérifiée automatiquement » si son
  éditeur est connu et sa page archivée, sinon « Citation retrouvée, source non évaluée », et le pseudonyme du
  contributeur.
- **En attente de relecture** : les mots ne sont retrouvés qu’en partie (hors des guillemets, phrase coupée,
  accents différents, mots du journaliste au milieu), la page a disparu, ou la proposition recouvre un propos déjà
  là. Une personne décidera ; d’ici là, rien n’est public. Un propos dont les mots sont **absents** d’une page lue
  en entier n’est jamais publié.
- **Non vérifiable** : la page n’a pas pu être lue (réservée aux abonnés, vide sans JavaScript, refus du site). Le
  propos d’un contributeur régulier (assez ancien, avec des propositions déjà publiées et sans incident récent) est
  publié avec ce niveau, hors de la recherche par défaut ; celui d’un nouveau contributeur attend une relecture.
- **Refusé** : la personnalité n’est plus suivie, ou les mêmes mots sont déjà publiés pour cette source.

Le contributeur voit, pour chaque proposition, les contrôles faits et leur résultat. Il ne voit pas pourquoi une
proposition ressemble à un propos déjà là : ce propos peut ne pas être public.

**La relecture.** Une personne de la modération décide chaque proposition en attente. Elle relit la **copie
gardée** de la page, celle que le programme a lue, jamais la page telle qu’elle est devenue depuis ; le programme
relance ses contrôles sur cette copie et dit ce qu’une publication montrerait :

- les mots **tels que la page les écrit**, quand ils y sont retrouvés ;
- les mots tapés par le contributeur seulement quand la copie ne peut pas les montrer (page réservée aux abonnés,
  page lue en partie) ou pour une vidéo ou un enregistrement sonore : la personne atteste alors les avoir lus ou
  entendus tels quels à la source, et que ce sont bien les mots de la personnalité (entre guillemets, ou dits de sa
  voix). Une vidéo ou un son s’ouvre au moment que le contributeur a donné, quand le site qui l’héberge le permet
  (YouTube, Vimeo, un fichier son ou vidéo) ; publiés, ses mots portent ce moment partout où ils sont montrés ;
- pour des mots hors des guillemets, des mots qu’un tweet cite, ou le tweet d’un compte que nous n’avons pas
  vérifié, la personne atteste que ce sont bien les mots de la personnalité, pas ceux d’un journaliste ou d’un
  autre compte.

Aucune relecture ne publie des mots que la copie contredit ou qui diffèrent de ceux proposés, un retweet, un
propos dont la page n’a pas pu être lue ni gardée, ni des mots qui recouvrent un propos masqué ou retiré par la
modération. Le propos publié porte le niveau « Vérifiée par un relecteur ». Chaque décision, publication ou refus,
est enregistrée avec les faits constatés et la règle appliquée, et envoyée au contributeur. Une décision prise par
une personne (un refus, le masquage d’un propos publié) peut être contestée une fois par le contributeur, depuis la
page de sa proposition ; la réponse est définitive sur le site ([Contester une décision](/cgu#recours)). Tant que le
site n’a qu’un mainteneur, il relit aussi ses propres propositions, et répond aux recours contre ses propres
décisions.

**Les personnes proposées.** Un contributeur peut proposer une personnalité que le site ne présente pas. Une
personne de la modération lit alors sa fiche Wikidata, au moment de décider : la personnalité n’est ajoutée que si
cette fiche est celle d’un être humain, sous un des noms que Wikidata lui donne. Ses partis et fonctions viennent de
cette fiche. Si la fiche donne son identifiant de député à l’Assemblée nationale, il est gardé : ses interventions en
séance lui sont attribuées par cet identifiant officiel, sauf celles que le compte rendu attribue à un autre nom que
son nom affiché. Un nom écrit autrement ne lui attribue aucun propos, et ses tweets sont relus par une personne tant que
nous n’avons pas vérifié son compte X nous-mêmes.

Limites connues, mesurées mais pas filtrées :

- des mots entre guillemets peuvent être ceux d’une autre personne citée dans le même article ;
- un compte rendu où parlent plusieurs personnes peut prêter à la même confusion ;
- une traduction entre guillemets peut passer pour les mots de la personne.

Mesuré sur 300 cas de pages fictives écrites pour cela et mises de côté pendant le réglage : aucune citation
modifiée n’a été publiée (au plus 1,9 % avec une confiance de 95 %), et 96 % des vraies citations sous une forme
acceptée (entre guillemets, dans un compte rendu officiel, dans un tweet) l’ont été sans relecture ; les autres
attendent une personne. Sur de vraies pages, la mesure viendra plus tard.

Un propos publié à tort peut être signalé (voir plus bas).

## Les jeux de propos envoyés en un fichier {#jeux}

Un grand jeu de propos (par exemple les débats d’une autre assemblée) peut être apporté par un contributeur à qui
l’équipe a donné le rôle d’import. Il le convertit d’abord au format d’entrée du site, une ligne par propos, avec la
page publique de chaque propos, puis envoie le fichier sous une seule licence.

1. Le fichier est lu en entier, avec les règles de toute proposition (une page publique, ni tweet, ni son, ni vidéo)
   et celles du format. Une seule erreur le refuse tout entier ; le rapport dit la ligne, le champ et la raison.
2. Le fichier devient un **lot**. Rien n’en est public tant qu’une personne de l’équipe ne l’a pas décidé.
3. Le vérificateur automatique tire au hasard jusqu’à 20 lignes du lot et cherche leurs mots, tels quels, dans leurs
   pages. Le tirage est enregistré, et personne ne le choisit. La personne qui a envoyé le lot ne le voit jamais :
   seule l’équipe le lit, pour décider.
4. Une personne de l’équipe lit le résultat, les lignes contredites en tête (des mots absents de leur page), puis
   accepte ou refuse le lot entier, avec les faits et la règle appliquée.
5. À l’acceptation, seules sont publiées les lignes non tirées et les lignes tirées dont les mots ont été trouvés.
   Une ligne contredite, ou que le vérificateur n’a pas pu confirmer, n’est jamais publiée ; une ligne déjà sur le
   site non plus. Des mots qu’une vérification a déjà trouvés absents de leur page (dans un lot précédent, ou dans une
   proposition envoyée seule) ne sont jamais publiés par un lot, même s’ils n’ont pas été tirés.
6. Les propos publiés portent le niveau « Vérifiée sur un échantillon », le pseudonyme du compte d’import et la
   licence du jeu. Le lot ne garde aucune copie des pages.
7. L’équipe peut retirer un lot accepté en entier : ses propos ne sont plus publics. La personne qui l’a envoyé peut
   contester ce retrait une fois.

Limite : une ligne qui n’a pas été tirée n’a pas été comparée à sa page. Une erreur rare dans un grand jeu peut donc
passer ; si vous en voyez une, signalez le propos (voir plus bas).

## Les tweets {#tweets}

Un contributeur peut aussi proposer un tweet d’une personnalité suivie, par son adresse sur x.com, sans date : le
jour vient du tweet. Le site ne parcourt jamais X et n’utilise pas son interface payante. Il demande seulement ce
tweet au service d’intégration de X (oEmbed), celui qui permet d’afficher un tweet sur un autre site. Le fichier
robots.txt de ce service demande aux robots de ne pas l’appeler ; nous l’appelons malgré tout, pour ce seul usage,
sur la foi de la documentation de X qui le présente comme ouvert aux sites. C’est la seule exception à cette règle :
elle sera revue avec un juriste avant l’ouverture du site.

Ce que vérifie le programme :

- **le compte** : le tweet doit avoir été écrit par un compte de la personne que nous avons vérifié nous-mêmes. Le
  nom de compte écrit dans l’adresse ne compte pas, seul compte l’auteur que donne X. Un compte indiqué seulement par
  Wikidata, un autre compte ou un retweet : une personne relira ;
- **les mots** : les mots proposés doivent être ceux du tweet, dans le même ordre. Les guillemets ne sont pas
  demandés, puisque le tweet est écrit par la personne. Mais des mots que le tweet met lui-même entre guillemets
  sont ceux de quelqu’un d’autre, ou peuvent l’être : une personne relira toute proposition qui en contient, ou
  qu’un guillemet touche, de quelque forme qu’il soit. Des mots cités sans guillemets (après un tiret de dialogue,
  après « X : ») ne se voient pas : c’est une limite connue. C’est le texte du tweet qui est publié. Des mots absents du tweet ne sont jamais publiés ;
- **la date** : c’est le jour que X écrit sous le tweet. Il doit s’accorder avec l’heure que donne le numéro du tweet
  (la veille, le jour même ou le lendemain, car X ne dit pas dans quel fuseau horaire il l’écrit) ; sinon, une
  personne relira.

Un tweet qui remplit ces trois conditions est publié avec le niveau « Citation vérifiée automatiquement », sa date
au jour près et un lien vers le tweet sur x.com. Un tweet introuvable, supprimé ou protégé n’est jamais publié
sans relecture, quel que soit le contributeur. La réponse du service de X est gardée comme copie privée, comme une
page.

La page d’une personne donne ses comptes sur X : d’abord ceux que nous avons vérifiés, puis ceux qu’indique
seulement Wikidata, signalés comme non vérifiés par nos soins.

Limites connues :

- un compte vérifié peut écrire les mots d’une autre personne sans les présenter comme un retweet (une phrase
  recopiée) ;
- la façon dont X présente un retweet, ou un tweet qui en cite un autre, n’a pas encore été vérifiée sur de vrais
  tweets ;
- un tweet supprimé sur X après sa publication ici reste publié tant que personne ne le signale ;
- un compte qui change de nom doit être vérifié de nouveau. Les comptes sont reconnus par leur nom : tant que
  l’ancien nom reste dans notre liste, quelqu’un qui le reprendrait sur X verrait ses tweets publiés comme ceux de la
  personne. Nous retirons l’ancien nom dès que nous apprenons le changement.

## L’historique d’une prise de parole {#historique}

La page d’une prise de parole donne son texte complet, ce qui a été dit juste avant et juste après, sa source et,
quand elle existe, une copie archivée de cette source. Elle montre aussi son historique : chaque version, sa date,
son auteur (un robot d’import, une personne, ou « la modération » pour une décision de modération, qui ne nomme
pas la personne qui l’a prise), son motif et ce qui a changé dans le texte. Rien n’est corrigé en
silence. Une version écrite quand la prise de parole n’était pas publiée est listée sans son détail.

## La page d’une personne et ses thèmes {#themes}

La page d’une personne montre qui elle est (son nom, ses partis et ses fonctions avec leurs dates, repris de
Wikidata), combien de ses prises de parole sont dans notre corpus et sur quelle période, les thèmes qu’elle a
abordés et la liste de ses prises de parole, de la plus récente à la plus ancienne. Cette page ne montre que ce que
contient le corpus, pas tout ce que la personne a dit.

Les thèmes viennent d’une liste fixe, écrite à la main : chaque thème a un nom, une définition et quelques phrases
d’exemple rédigées pour la liste (ce ne sont les propos de personne). Un programme compare chaque passage à ces
définitions et à ces exemples, et lui donne les thèmes dont il est assez proche. Un passage peut avoir plusieurs
thèmes, ou aucun.

- **L’attribution est automatique et peut se tromper** : un passage peut recevoir un thème qui ne lui correspond
  pas, ou manquer d’un thème dont il parle.
- Le nombre affiché à côté d’un thème compte des passages, pas des prises de parole.
- Un thème sert à retrouver des prises de parole. Il ne dit rien de la position de la personne sur ce sujet.
- Chaque attribution garde la version de la liste et des réglages qui l’ont produite. Quand la liste change, tous
  les passages sont comparés de nouveau.

Dans la liste des prises de parole, l’extrait affiché est toujours un morceau exact du texte. Le signe « […] »
indique que la prise de parole continue avant ou après l’extrait ; le lien « Lire la prise de parole » en donne le
texte complet.

## Mesures de qualité {#mesures}

La qualité de la recherche, du classement et de l’attribution des thèmes se mesure sur des jeux d’exemples annotés à
la main. Ces mesures ne sont pas encore publiées : l’annotation est en cours. Elles figureront ici, avec leur date,
avant l’ouverture du site au public.

## Signaler une erreur {#erreurs}

- Un classement qui vous semble faux : le bouton « Ce classement me semble faux », qui s’ouvre par « Plus » sous
  chaque passage classé.
  Une personne de la modération relit chaque retour. Un retour retenu peut servir à corriger les exemples qui
  mesurent le classement : le passage et le bon classement, jamais votre commentaire.
- Un contenu à signaler : le lien « Signaler » d’un passage (sous « Plus ») ou d’une prise de parole ouvre le formulaire de la
  page [Signaler](/signaler). Chaque signalement est décidé par une personne, jamais par un programme ; si vous
  avez donné une adresse, la décision vous est envoyée ([Suite donnée](/contact-dsa#suite)).
- Vous êtes la personne citée, ou vous la représentez : le lien « Droit de réponse » d’une prise de parole ouvre
  le formulaire de la page [Droit de réponse](/droit-de-reponse).

## Vos données {#donnees}

Le site se consulte sans compte. Votre adresse IP n’est jamais enregistrée : seule une empreinte chiffrée sert à
limiter les abus. Un compte n’est demandé que pour contribuer ; ce qu’il enregistre est décrit sur la page
[Confidentialité](/confidentialite#compte). Une hypothèse saisie est gardée avec son résultat, puis supprimée. Un retour sur un classement est
gardé sans aucune information sur son auteur. La page [Confidentialité](/confidentialite#durees) dit combien de
temps chaque donnée est gardée.

Le titre d’une page de résultat ne contient jamais l’hypothèse, et ces pages ne sont pas proposées aux moteurs de
recherche.

## Licences {#licences}

Les comptes rendus de l’Assemblée nationale sont réutilisés sous la Licence Ouverte 2.0 (Etalab). Le code du site
est publié sous licence AGPL-3.0, la base de données sous licence ODbL 1.0.
