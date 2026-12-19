# IDEAS: a prompt descriptor library

A big, searchable box of words and phrases for the text-to-image queue.
Use Ctrl+F / `grep -i` for a word ("spear", "watercolour", "tavern", "angry"). Most sections also carry tags such as `#kids`, `#sticker`, `#3d-ready`, `#building`, `#scenery`, `#monster` and `#cute`.

**How to use this file:** pick one phrase from a few sections and join them into plain sentences (see the formula below). Don't paste whole lists in. Both models (klein and qwen) read sentences far better than piles of tags.

---

## Contents

1. [The prompt formula](#1-the-prompt-formula)
2. [Ready-made recipes per game](#2-ready-made-recipes-per-game)
3. [Art styles and mediums](#3-art-styles-and-mediums)
4. [Line, shading and rendering](#4-line-shading-and-rendering)
5. [Colour palettes](#5-colour-palettes)
6. [Lighting](#6-lighting)
7. [Camera, view and framing](#7-camera-view-and-framing)
8. [Faces, expressions and emotions](#8-faces-expressions-and-emotions)
9. [Poses, body language and actions](#9-poses-body-language-and-actions)
10. [Body types, proportions and features](#10-body-types-proportions-and-features)
11. [Character archetypes and roles](#11-character-archetypes-and-roles)
12. [Fantasy peoples and folk](#12-fantasy-peoples-and-folk)
13. [Monsters and creatures](#13-monsters-and-creatures)
14. [Cute creatures, fairies and kids' characters](#14-cute-creatures-fairies-and-kids-characters)
15. [Animals, real and stylised](#15-animals-real-and-stylised)
16. [Clothing, costume and armour](#16-clothing-costume-and-armour)
17. [Weapons](#17-weapons)
18. [Shields, tools and gear](#18-shields-tools-and-gear)
19. [Items, loot and props](#19-items-loot-and-props)
20. [Food and drink](#20-food-and-drink)
21. [Materials and surface textures](#21-materials-and-surface-textures)
22. [Buildings by type](#22-buildings-by-type)
23. [Architectural styles](#23-architectural-styles)
24. [Building parts (modular kit pieces)](#24-building-parts-modular-kit-pieces)
25. [Interiors and furniture](#25-interiors-and-furniture)
26. [Dungeons, caves and ruins](#26-dungeons-caves-and-ruins)
27. [Scenery: biomes and landscapes](#27-scenery-biomes-and-landscapes)
28. [Terrain, rocks and ground](#28-terrain-rocks-and-ground)
29. [Plants, trees and flowers](#29-plants-trees-and-flowers)
30. [Water features](#30-water-features)
31. [Weather, time of day and seasons](#31-weather-time-of-day-and-seasons)
32. [Vehicles, mounts and transport](#32-vehicles-mounts-and-transport)
33. [Magic, VFX and effects](#33-magic-vfx-and-effects)
34. [UI, icons and game graphics](#34-ui-icons-and-game-graphics)
35. [Stickers and the paint-play game](#35-stickers-and-the-paint-play-game)
36. [Themes, settings and genres](#36-themes-settings-and-genres)
37. [Mood and atmosphere words](#37-mood-and-atmosphere-words)
38. [Size, scale and shape language](#38-size-scale-and-shape-language)
39. [Ageing, wear and condition](#39-ageing-wear-and-condition)
40. [Saying "don't" without a negative prompt](#40-saying-dont-without-a-negative-prompt)
41. [Example prompts (copy and adapt)](#41-example-prompts-copy-and-adapt)

---

## 1. The prompt formula

The order matters a little: models weigh earlier words slightly more. A good default order is:

> **[style/medium]** of **[subject]**, **[key details: body, clothes, props]**, **[pose/expression]**, **[view/framing]**, **[background]**, **[lighting]**, **[colour palette]**, **[finish/quality words]**.

Example:

> A cel-shaded game character illustration of a stocky kobold scout with a short iron-tipped spear and patched leather armour, snarling with bared teeth, crouched ready to strike, three-quarter view, full body, plain white background, soft even lighting, earthy greens and rusty oranges, clean readable silhouette.

### For images that will become 3D models (Hunyuan3D) `#3d-ready`

Always include most of these:

- single subject, centred, full body in frame
- plain white background / plain light grey background
- front view, or three-quarter view (front views give the most symmetrical meshes)
- neutral standing pose / A-pose / arms slightly away from the body
- soft even lighting, no harsh shadows, no cast shadow on the ground
- clean readable silhouette, nothing cropped at the edges
- matte surfaces (strong reflections and glare confuse the 3D model)
- whole object visible, no motion blur, no depth-of-field blur

Avoid these for 3D:

- groups of characters
- cluttered backgrounds
- dramatic rim lighting
- extreme foreshortening
- flowing hair or capes that hide the body
- thin floating parts (loose chains, smoke, particles)

### For stickers `#sticker`

Use these:

- die-cut sticker
- thick white border around the shape
- bold clean outlines
- flat bright colours
- simple shapes
- isolated on plain white

### For tiles, terrain and textures `#texture`

Use these:

- seamless tileable texture
- top-down flat view
- even lighting
- no perspective
- no objects in the centre

### For icons `#icon`

Use these:

- game inventory icon
- single object, centred
- slight three-quarter angle
- bold outline
- simple background or transparent-style plain background
- readable at small size

---

## 2. Ready-made recipes per game

### Sticker paint-play game for kids `#kids` `#sticker`

**Base style line:**

> A cute die-cut sticker illustration, thick white border, bold rounded black outlines, flat bright cheerful colours, simple friendly shapes, big sparkly eyes, isolated on a plain white background.

**Colouring-page variant (for the "paint" half):**

> A simple children's colouring page line drawing, thick clean black outlines only, no shading, no colour, large open areas to colour in, plain white background.

**Matching pair trick:** generate the colouring page and the coloured sticker with the **same seed and the same subject sentence**. Only change the style line. They often come out with matching shapes.

**Subjects that work for kids:**
- smiling animals in hats
- vehicles with faces
- fruit and vegetable characters
- friendly dinosaurs
- baby dragons
- fairies
- unicorns
- ocean creatures
- space rockets
- dress-up outfits
- food stickers
- weather with faces (smiling sun, sleepy cloud)
- alphabet animals
- seasonal sets (Easter, Halloween-not-scary, Christmas, birthday)

**Keep it kid-safe:** say "friendly", "smiling", "gentle", "rounded", "soft". Avoid "scary", "blood" and "sharp teeth".

### Kruble games `#kruble`

Fill in your own world's rules here. Some useful base style lines:

- **Chunky and readable:** chunky stylised game art, exaggerated proportions, bold silhouettes, hand-painted textures, warm saturated colours, plain white background.
- **Grim and gritty:** dark gritty fantasy concept art, muted earthy palette, rough brushwork, heavy shadows.
- **Toy-like:** low-poly-style render, flat-shaded facets, clean pastel colours, toy-like proportions.

### Buildings and scenery assets `#building` `#scenery`

**Base style line:**

> A stylised game environment asset of [building], isolated on a plain white background, three-quarter view from slightly above, whole building visible including its base, hand-painted textures, soft even daylight, clean readable shapes.

For modular kit pieces, add "single modular piece, straight-on front view, orthographic, flat even lighting".

---

## 3. Art styles and mediums

### Painting and traditional media `#style`

- watercolour
- soft watercolour wash
- loose watercolour with bleeding edges
- wet-on-wet watercolour
- watercolour and ink
- gouache
- flat gouache
- opaque gouache illustration
- acrylic painting
- impasto oil painting
- classical oil painting
- alla prima oil sketch
- pastel
- soft chalk pastel
- oil pastel
- crayon drawing
- wax crayon
- coloured pencil
- graphite pencil sketch
- charcoal drawing
- conté crayon
- ink wash (sumi-e)
- pen and ink cross-hatching
- fineliner
- ballpoint pen sketch
- marker rendering
- copic marker illustration
- linocut print
- woodcut
- risograph print
- screen print
- etching
- engraving
- lithograph
- tempera
- egg tempera
- fresco
- stained glass
- mosaic
- tapestry
- embroidery
- cross-stitch
- paper cut-out
- layered paper craft
- collage
- torn-paper collage
- origami
- clay / claymation
- plasticine
- felt
- knitted wool
- crochet amigurumi
- needle felting
- papier-mâché
- wood carving
- chalkboard drawing
- spray-paint graffiti
- airbrush

### Digital and illustration styles `#style`

- cel-shaded
- flat vector illustration
- vector art with gradients
- clean line art
- comic book inks
- manga
- anime key visual
- chibi
- cartoon
- Saturday-morning cartoon
- rubber-hose cartoon
- 1930s cartoon style
- children's picture-book illustration
- storybook illustration
- fairy-tale book plate
- concept art
- painterly concept art
- matte painting
- splash art
- trading card art
- tabletop RPG book illustration
- character sheet
- model sheet
- turnaround sheet
- pixel art (8-bit, 16-bit, 32-bit)
- isometric pixel art
- voxel art
- low-poly
- flat-shaded low-poly
- PS1-style low-poly
- hand-painted game texture style
- stylised 3D render
- toy-like 3D render
- soft 3D clay render
- vinyl toy
- designer toy
- plush toy
- action figure
- tin toy
- wooden toy
- LEGO-like brick style (describe it as "plastic building-brick style", not by brand name)
- papercraft
- diorama
- tilt-shift miniature
- infographic
- blueprint
- technical drawing
- architectural elevation
- exploded view diagram
- sticker art
- kawaii
- chibi kawaii
- pastel goth
- y2k
- vaporwave
- synthwave
- art nouveau
- art deco
- ukiyo-e woodblock
- medieval illuminated manuscript
- Celtic knotwork illustration
- Persian miniature painting
- Aboriginal-inspired dot painting style (consider cultural sensitivity)
- folk art
- Scandinavian folk art
- Mexican folk art (alebrije-style)
- Russian lacquer box painting
- Bauhaus
- Memphis design
- psychedelic poster
- propaganda poster
- travel poster
- tarot card
- playing card
- heraldic illustration
- naturalist field-guide illustration
- botanical illustration
- scientific illustration
- medical diagram style (non-gory)

### Rendering looks `#style`

- photorealistic
- hyperreal
- cinematic still
- studio product photo
- macro photograph
- polaroid
- film grain
- analogue film
- black and white photo
- sepia
- daguerreotype
- night-vision
- thermal camera
- X-ray style
- hologram
- neon wireframe

---

## 4. Line, shading and rendering

### Line `#line`

- thick bold outlines
- thin delicate linework
- uniform line weight
- varied line weight
- sketchy lines
- confident clean lines
- wobbly hand-drawn lines
- no outlines (lineless)
- coloured outlines
- white outline
- double outline
- chunky black contour
- ink brush lines
- scratchy pen lines
- ligne claire (clear line)

### Shading `#shading`

- flat colour, no shading
- two-tone cel shading
- three-tone cel shading
- soft gradient shading
- painterly shading
- hatching
- cross-hatching
- stippling
- halftone dots
- ambient occlusion
- rim light shading
- toon shading
- chiaroscuro
- soft airbrushed shading
- grainy texture shading
- risograph grain
- paper texture

### Finish and quality phrases

These are natural-language phrases, so they work for both models:

- clean readable silhouette
- crisp edges
- highly detailed
- intricate details
- simple shapes
- minimal detail
- polished
- professional illustration
- consistent style
- sharp focus
- tidy composition
- balanced composition
- strong shape language
- appealing proportions

---

## 5. Colour palettes

### Named palettes `#colour`

- pastel
- soft pastel rainbow
- candy colours
- sorbet colours
- macaron colours
- bright primary colours
- saturated rainbow
- neon
- fluorescent
- earthy tones
- autumn palette (rust, ochre, burgundy, olive)
- spring palette (mint, blossom pink, butter yellow)
- summer palette (sky blue, sunflower yellow, coral)
- winter palette (icy blue, silver, white, pine green)
- monochrome
- duotone
- tritone
- black and white
- greyscale with one accent colour
- muted desaturated
- washed-out
- sun-faded
- jewel tones (emerald, sapphire, ruby, amethyst)
- metallics (gold, silver, bronze, copper)
- royal (purple and gold)
- forest (moss, bark brown, fern green)
- ocean (teal, navy, seafoam)
- desert (sand, terracotta, dusty rose)
- volcanic (black, ember orange, lava red)
- arctic (white, pale cyan, steel grey)
- swamp (murky green, brown, sickly yellow)
- graveyard (cold grey, bone white, moonlight blue)
- cyberpunk (magenta, cyan, deep purple)
- retro 70s (mustard, burnt orange, avocado)
- 80s (hot pink, electric blue)
- 90s (teal, purple, lime)
- sepia
- vintage
- Game Boy greens
- CGA palette
- NES palette
- limited 16-colour palette
- complementary colours
- analogous colours
- warm palette
- cool palette
- high contrast
- low contrast
- harmonious palette

### Colour words (more specific than "red") `#colour`

- **Reds:** crimson, scarlet, vermilion, cherry, brick, rust, maroon, wine, blood red.
- **Pinks:** blush, rose, salmon, coral, bubblegum, magenta, fuchsia, peach.
- **Oranges:** tangerine, amber, apricot, pumpkin, burnt orange, copper, ginger.
- **Yellows:** lemon, butter, mustard, ochre, gold, saffron, honey, canary.
- **Greens:** mint, sage, olive, moss, emerald, jade, lime, chartreuse, forest, pine, seafoam.
- **Blues:** sky, baby blue, cornflower, cobalt, navy, teal, turquoise, cerulean, ultramarine, steel blue, ice blue.
- **Purples:** lavender, lilac, violet, plum, amethyst, mauve, orchid, indigo.
- **Browns:** chocolate, caramel, tan, umber, sienna, walnut, mahogany, khaki, taupe.
- **Neutrals:** ivory, cream, bone, ash, charcoal, slate, pewter, smoke, off-white.

---

## 6. Lighting

### General `#lighting`

- soft even lighting
- flat lighting
- studio softbox lighting
- overcast diffuse light
- golden hour
- blue hour
- midday sun
- harsh noon sun
- low sun
- backlit
- rim lighting
- edge light
- top light
- under-lighting (spooky)
- side lighting
- split lighting
- Rembrandt lighting
- dramatic chiaroscuro
- candlelight
- firelight
- torchlight
- lantern glow
- moonlight
- starlight
- bioluminescent glow
- neon glow
- magical glow
- volumetric light rays
- god rays
- dappled light through leaves
- light shafts in dust
- caustics (light through water)
- glowing eyes
- glowing runes
- emissive crystals
- warm interior glow from windows
- cool ambient light
- warm key light with cool fill

### For game assets specifically

- **For 3D, icons and stickers:** soft even lighting, no cast shadows.
- **For moody concept art:** low-key lighting, deep shadows.
- **For kids' content:** bright cheerful sunlight, soft and warm.

---

## 7. Camera, view and framing

### Views `#view`

- front view
- back view
- side view (profile)
- three-quarter view
- three-quarter back view
- top-down view
- bird's-eye view
- worm's-eye view
- low angle
- high angle
- eye level
- isometric view
- dimetric view
- orthographic
- straight-on elevation
- cross-section / cutaway view
- exploded view
- over-the-shoulder
- first-person view

### Framing `#framing`

- full body
- head to toe
- knee-up (cowboy shot)
- waist-up
- bust portrait
- headshot
- close-up
- extreme close-up
- wide shot
- establishing shot
- panorama
- centred composition
- rule of thirds
- symmetrical composition
- negative space
- vignette
- framed by trees
- framed by an archway

### Sheets and multi-view `#sheet`

- character turnaround sheet with front, side and back views
- model sheet with expressions
- expression sheet with six faces
- pose sheet
- item sheet showing several variations
- weapon set lined up in a row
- icon set in a 4x4 grid
- sprite sheet
- walk cycle frames
- sticker sheet with eight stickers
- colour variations of the same character

(Use sheets for ideas, not for 3D. For a 3D model, generate one view of one subject.)

### Lenses and photo terms

These steer the look even in illustration:

- wide-angle lens
- fisheye
- telephoto compression
- macro lens
- shallow depth of field
- deep focus
- tilt-shift
- 35mm
- 85mm portrait lens

---

## 8. Faces, expressions and emotions

### Angry and aggressive `#angry` `#face`

- angry scowl
- furious snarl
- bared teeth
- gritted teeth
- clenched jaw
- furrowed brow
- deep frown
- narrowed eyes
- glaring
- seething
- red-faced with rage
- veins bulging
- nostrils flaring
- roaring
- war cry
- battle-crazed
- feral grin
- menacing smirk
- sneer
- grimace
- growling
- hissing
- spitting with rage
- foaming at the mouth (careful with kids)
- eyes burning with fury
- teeth clenched around a dagger

### Evil and sinister `#evil`

- sinister grin
- malicious smile
- cruel smirk
- cold dead eyes
- hollow glowing eyes
- unblinking stare
- predatory gaze
- scheming look
- villainous cackle
- maniacal laughter
- menacing shadowed face
- smug and condescending

### Happy and friendly `#happy` `#kids`

- big beaming smile
- toothy grin
- gentle smile
- shy smile
- laughing
- giggling
- joyful
- delighted
- cheerful
- winking
- rosy cheeks
- sparkly eyes
- star-shaped eyes
- heart-shaped eyes
- closed happy eyes (^‿^)
- excited
- proud
- friendly wave
- warm expression

### Sad and soft `#sad`

- teary eyes
- crying
- sobbing
- pouting
- lip trembling
- downcast eyes
- forlorn
- melancholy
- lonely
- wistful
- sleepy
- yawning
- drowsy half-closed eyes
- bored

### Surprised and scared `#scared`

- wide-eyed surprise
- gasping
- jaw dropped
- shocked
- startled
- terrified
- trembling
- cowering
- nervous sweat drop
- worried
- anxious
- confused
- puzzled head tilt
- embarrassed blush
- flustered

### Determined and heroic `#heroic`

- determined
- steely gaze
- confident smirk
- brave
- noble
- stoic
- calm and focused
- battle-ready
- defiant
- proud chin raised
- serene
- wise
- kind
- weary veteran
- haunted

### Silly and comic `#silly` `#kids`

- goofy grin
- tongue sticking out
- cross-eyed
- derpy
- mischievous
- cheeky
- smug
- deadpan
- unimpressed
- dramatic gasp
- over-the-top tears
- comically angry with steam from ears
- dizzy spiral eyes

### Eyes `#eyes`

- big round eyes
- beady eyes
- button eyes
- glowing eyes
- slit pupils
- cat eyes
- compound insect eyes
- many eyes
- a single cyclops eye
- heterochromia
- empty white eyes
- starry eyes
- sparkling anime eyes
- sleepy eyes
- eyepatch
- monocle
- goggles

### Mouths and teeth `#mouth`

- tusks
- fangs
- underbite with jutting tusks
- needle teeth
- rows of shark teeth
- buck teeth
- gap-toothed grin
- toothless
- beak
- mandibles
- tentacle beard
- forked tongue
- whiskers

---

## 9. Poses, body language and actions

### Neutral (3D-friendly) `#3d-ready`

- standing straight
- A-pose with arms slightly away from body
- T-pose
- relaxed idle stance
- feet shoulder-width apart
- hands at sides
- holding weapon at side

### Combat `#combat`

- battle stance
- crouched ready to strike
- lunging with spear
- thrusting spear forward
- overhead axe swing
- sword raised high
- blocking with shield
- drawing a bow
- aiming crossbow
- throwing a javelin
- casting a spell with outstretched hand
- charging forward
- leaping attack
- parrying
- dual-wielding
- shield wall stance
- defensive crouch
- victory pose
- wounded and kneeling

### Everyday and character `#pose`

- arms crossed
- hands on hips
- waving
- pointing
- shrugging
- thinking with hand on chin
- sitting cross-legged
- sitting on a barrel
- leaning on a staff
- carrying a heavy sack
- reading a book
- sleeping curled up
- dancing
- jumping for joy
- running
- tiptoeing
- sneaking
- hiding behind a shield
- peeking around a corner
- climbing
- swimming
- flying
- floating
- riding
- cooking
- forging at an anvil
- fishing
- gardening
- painting
- playing a lute
- drinking from a tankard
- eating

### Creature-specific `#monster`

- coiled to strike
- rearing up on hind legs
- prowling low to the ground
- wings spread wide
- hunched and lurking
- slithering
- hovering
- crawling on the ceiling
- emerging from the ground
- bursting out of water
- perched on a rock
- sleeping on a treasure hoard

---

## 10. Body types, proportions and features

### Proportions `#proportions`

- chibi proportions with big head
- super-deformed
- heroic proportions
- realistic proportions
- stocky and broad
- lanky and thin
- tall and willowy
- squat and round
- pot-bellied
- muscular
- hulking
- wiry
- frail
- hunched
- barrel-chested
- long-armed
- short-legged
- exaggerated cartoon proportions
- top-heavy
- pear-shaped
- chunky

### Features `#features`

**Head and skin:**
- horns (curled, ram, antler, broken, single)
- pointed ears
- floppy ears
- antennae
- mohawk
- topknot
- braided beard
- scars across face
- tattoos
- war paint
- tribal markings
- freckles
- warts
- scales
- feathers
- fur
- shell plates
- bark skin
- crystal growths
- moss growing on shoulders
- mushrooms sprouting from back

**Body:**
- tail (fluffy, lizard, scorpion, forked)
- wings (feathered, bat, insect, butterfly, dragonfly, mechanical)
- extra arms
- claws
- talons
- hooves
- paws
- webbed feet
- tentacles
- glowing veins
- stitched patchwork body
- mechanical prosthetic arm
- peg leg
- hook hand

---

## 11. Character archetypes and roles

### Fighters `#character`

- warrior
- knight
- paladin
- barbarian
- berserker
- gladiator
- samurai
- ronin
- spearman
- pikeman
- hoplite
- legionnaire
- viking raider
- shieldmaiden
- crusader
- templar
- mercenary
- sellsword
- duelist
- fencer
- brawler
- pit fighter
- guard
- town watchman
- royal guard
- bodyguard
- squire
- militia farmer with pitchfork

### Sneaky types

- rogue
- thief
- assassin
- ninja
- bandit
- highwayman
- pirate
- smuggler
- spy
- scout
- ranger
- hunter
- trapper
- poacher
- cutpurse
- pickpocket
- treasure hunter

### Magic users

- wizard
- witch
- sorcerer
- warlock
- necromancer
- druid
- shaman
- cleric
- priest
- priestess
- monk
- oracle
- seer
- alchemist
- enchanter
- illusionist
- elementalist
- pyromancer
- cryomancer
- storm caller
- summoner
- hexer
- hedge witch
- bog witch
- apprentice mage
- archmage
- battlemage

### Support and townsfolk `#npc`

- blacksmith
- innkeeper
- barmaid
- merchant
- shopkeeper
- travelling peddler
- farmer
- miller
- baker
- butcher
- fishmonger
- cook
- tailor
- cobbler
- carpenter
- mason
- miner
- lumberjack
- shepherd
- herbalist
- healer
- doctor
- apothecary
- scholar
- scribe
- librarian
- cartographer
- bard
- minstrel
- jester
- court fool
- noble
- king
- queen
- prince
- princess
- duke
- baroness
- advisor
- tax collector
- beggar
- urchin
- street kid
- old crone
- grandpa
- town crier
- gravedigger
- lamplighter
- chimney sweep
- stable hand
- beekeeper
- potter
- glassblower
- jeweller
- toymaker
- clockmaker
- inventor
- tinkerer

### Modern, sci-fi and other

- astronaut
- space marine
- pilot
- mechanic
- engineer
- hacker
- android
- cyborg
- robot butler
- mad scientist
- detective
- explorer
- archaeologist
- cowboy
- sheriff
- outlaw
- deep-sea diver
- firefighter
- chef
- postal worker
- superhero
- supervillain
- sidekick
- zombie survivor

---

## 12. Fantasy peoples and folk

`#race` `#fantasy`

### Small folk
- kobold
- goblin
- gremlin
- gnome
- halfling
- hobbit-like burrow folk (describe it, don't name the franchise)
- pixie
- sprite
- brownie
- leprechaun-like trickster
- imp
- redcap
- boggart
- mousefolk
- frogfolk
- mushroom folk
- acorn folk

### Medium folk
- human
- elf (wood, high, dark, snow)
- dwarf (mountain, deep, duergar-like grey)
- half-orc
- tiefling-like horned folk
- catfolk
- dogfolk
- foxfolk
- rabbitfolk
- birdfolk
- owlfolk
- crowfolk
- lizardfolk
- turtlefolk
- sharkfolk
- fishfolk
- insectfolk
- beetlefolk
- antfolk
- mothfolk
- dryad
- satyr
- faun
- centaur
- minotaur
- harpy
- naga
- merfolk

### Big folk
- orc
- ogre
- troll (forest, cave, bridge, snow)
- giant (hill, frost, fire, stone, cloud)
- cyclops
- ettin (two-headed)
- treant
- golem
- titan

### Undead and spirits
- skeleton
- zombie
- ghoul
- wight
- mummy
- vampire
- lich
- ghost
- wraith
- banshee
- spectre
- poltergeist
- will-o'-the-wisp
- haunted armour

### Elemental and odd
- fire elemental
- water elemental
- earth elemental
- air elemental
- ice elemental
- lightning elemental
- sand elemental
- mud golem
- crystal golem
- clockwork automaton
- living statue
- scarecrow
- living toy
- living candle
- living teapot

### Kobold variants (spears and attitude) `#kobold`

- scrappy kobold spearman with a bent iron spear
- kobold trap-maker with a bag of rusty caltrops
- kobold miner with a candle on his helmet
- kobold shaman with a bone rattle and a lizard-skull headdress
- kobold chieftain on a pile of stolen coins
- kobold slinger
- kobold dragon-worshipper with a red cloak
- tiny furious kobold with an oversized spear
- kobold sentry yawning at his post
- kobold cook stirring a cauldron

---

## 13. Monsters and creatures

`#monster`

### Beasts
- dire wolf
- warg
- giant spider
- giant scorpion
- giant centipede
- giant rat
- rat king
- giant bat
- cave bear
- owlbear-style feathered bear (describe it)
- sabre-tooth cat
- giant boar
- razorback
- giant toad
- giant leech
- giant beetle
- giant snail
- carnivorous plant
- mantrap
- giant crab
- kraken
- giant squid
- sea serpent
- giant eel
- anglerfish monster
- dire badger
- wolverine beast

### Dragons and reptiles `#dragon`

**Dragons:**
- red
- blue
- green
- black
- white
- gold
- bronze
- crystal
- shadow
- bone
- swamp
- forest
- sea
- storm
- lava
- frost
- fairy dragon
- baby dragon hatchling

**Other reptiles:**
- wyvern
- drake
- wyrm
- lindworm
- basilisk
- cockatrice
- hydra
- salamander
- giant lizard
- dinosaur-like raptor
- armoured ankylosaur beast

### Mythic
- griffin
- hippogriff
- chimera
- manticore
- sphinx
- phoenix
- thunderbird
- roc
- pegasus
- unicorn
- kirin
- kitsune
- tanuki spirit
- oni
- tengu
- kappa
- yeti
- wendigo (scary)
- jackalope
- wolpertinger
- bunyip
- yowie
- thunder lizard
- sea dragon
- leviathan
- behemoth

### Horror `#horror`

- eldritch horror
- tentacled abomination
- many-eyed beholder-style orb (describe it)
- flesh golem
- shambling mound
- swamp thing
- living shadow
- doppelganger
- mimic chest with teeth
- gelatinous cube-style slime (describe it)
- ooze
- slime
- plague rat swarm
- bone horror
- spider-legged nightmare
- mask with no face
- puppet with cut strings
- creepy doll
- scarecrow with a jack-o'-lantern head

### Constructs and machines `#construct`

- iron golem
- stone golem
- clay golem
- wooden puppet
- clockwork spider
- steam-powered knight
- war machine
- siege engine creature
- animated armour
- gargoyle
- living statue
- sentinel robot
- drone
- mech

### Monster descriptor phrases

- hulking brute with a crude club
- skittering swarm
- lumbering beast
- sleek predator
- armoured carapace
- chitinous plates
- oozing slime trail
- matted fur
- mangy hide
- rotting flesh (not for kids)
- bony spikes along the spine
- glowing weak spot
- crystal-studded hide
- moss-covered stone body
- covered in barnacles
- dripping venom
- smoke rising from nostrils
- ember-cracked skin
- frost-rimed fur
- crackling with lightning

### Cute-monster versions `#cute` `#kids`

Add "cute", "chubby", "round", "friendly" and "tiny" to any monster:

- cute chubby dragon
- tiny sleepy slime
- round fluffy yeti
- friendly little ghost with a blanket
- smiling mushroom monster
- baby kraken in a teacup
- cuddly vampire bat
- shy goblin child
- plush-toy zombie
- grumpy but adorable gargoyle

---

## 14. Cute creatures, fairies and kids' characters

`#cute` `#fairy` `#kids`

### Fairies and fae

- dainty fairy with dragonfly wings
- tiny flower fairy sleeping in a tulip
- dewdrop fairy
- moonlight fairy
- snowflake fairy
- autumn leaf fairy
- mushroom fairy
- berry fairy
- bluebell fairy
- daisy fairy
- rose fairy
- lily-pad fairy
- firefly fairy
- butterfly-winged sprite
- moth fairy with fuzzy antennae
- tooth fairy
- garden pixie
- forest nymph
- water sprite
- will-o'-wisp fairy
- fairy queen with a crown of buttercups
- fairy knight riding a bumblebee
- fairy baker with a thimble hat
- fairy postman delivering a leaf letter

### Fairy details

- translucent iridescent wings
- petal skirt
- acorn cap hat
- leaf dress
- dewdrop necklace
- dandelion-seed staff
- sparkling fairy dust trail
- glowing lantern made from a seed pod
- tiny bare feet
- barefoot on a mushroom
- flower crown
- butterfly hair clips
- curly hair with tiny flowers
- rosy cheeks
- gentle smile

### Soft watercolour fairy-style recipe `#watercolour`

> A delicate soft watercolour illustration of [fairy], loose wet-on-wet washes, gentle bleeding edges, pale pastel palette of blush pink, lavender and mint, fine ink linework, lots of white paper showing, dreamy and whimsical, children's storybook style.

### Cute animals (kids) `#kids`

- baby fox in a scarf
- bunny with a carrot backpack
- hedgehog with an apple
- red panda drinking tea
- otter holding a shell
- sleepy koala
- wombat in a raincoat
- kangaroo with a pocket full of flowers
- platypus explorer
- penguin in a beanie
- bear cub with honey
- duckling in rain boots
- kitten in a box
- puppy with a stick
- piglet in mud
- lamb with a bow
- cow with a flower crown
- frog prince
- snail with a house on its back
- ladybird
- bumblebee
- caterpillar
- butterfly
- owl in glasses
- sloth hugging a branch
- elephant with a balloon
- giraffe in a scarf
- lion cub
- tiger cub
- panda rolling
- whale spouting a rainbow
- octopus juggling
- jellyfish
- seahorse
- turtle
- axolotl
- capybara with an orange on its head
- quokka smiling

### Object characters `#kids`

- smiling sun
- sleepy moon
- winking star
- happy cloud
- raindrop
- rainbow with a face
- strawberry character
- avocado
- banana
- cupcake
- donut
- ice cream cone
- toast
- milk carton
- teapot
- teacup
- book
- pencil
- crayon
- paintbrush
- toy car with a face
- train
- rocket
- hot air balloon
- house with a face

### Kids' themes

- space adventure
- under the sea
- jungle safari
- farm
- dinosaur land
- fairy garden
- candy land
- toy box
- princess castle
- pirate ship
- construction site
- fire station
- bakery
- zoo
- circus (gentle)
- holiday sets
- seasons
- weather
- dress-up outfits
- feelings
- vehicles
- bugs
- pets

---

## 15. Animals, real and stylised

`#animal`

### Domestic
- dog breeds
- cat breeds
- horse
- pony
- donkey
- goat
- sheep
- pig
- cow
- chicken
- rooster
- duck
- goose
- rabbit
- guinea pig
- hamster
- parrot
- canary
- goldfish

### Wild
- wolf
- fox
- bear
- deer
- stag
- moose
- elk
- boar
- badger
- otter
- beaver
- raccoon
- skunk
- squirrel
- hedgehog
- mole
- bat
- owl
- hawk
- eagle
- falcon
- raven
- crow
- magpie
- heron
- crane
- swan
- frog
- toad
- newt
- snake
- lizard
- tortoise
- turtle
- crocodile
- alligator

### Exotic
- lion
- tiger
- leopard
- jaguar
- panther
- cheetah
- elephant
- rhino
- hippo
- giraffe
- zebra
- gorilla
- orangutan
- chimp
- lemur
- sloth
- toucan
- flamingo
- peacock
- chameleon
- komodo dragon
- kangaroo
- koala
- wombat
- platypus
- echidna
- emu
- cassowary
- kookaburra
- tasmanian devil
- dingo
- quokka

### Sea
- whale
- orca
- dolphin
- shark
- manta ray
- octopus
- squid
- jellyfish
- crab
- lobster
- starfish
- seahorse
- clownfish
- pufferfish
- anglerfish
- sea turtle
- seal
- walrus
- penguin

### Insects
- beetle
- stag beetle
- ant
- bee
- wasp
- butterfly
- moth
- dragonfly
- mantis
- grasshopper
- cricket
- ladybird
- firefly
- spider
- scorpion
- snail
- slug
- worm

### Stylisation phrases

- anthropomorphic
- standing upright and wearing clothes
- realistic wildlife illustration
- simplified geometric animal
- low-poly animal
- plush animal
- wooden toy animal
- origami animal
- armoured war beast version
- skeletal version
- crystal version
- mechanical version

---

## 16. Clothing, costume and armour

### Armour `#armour`

**Types:**
- leather armour
- studded leather
- padded gambeson
- chainmail
- ringmail
- scale mail
- lamellar
- brigandine
- splint mail
- plate armour
- full plate
- half plate
- samurai armour
- bone armour
- hide armour
- fur-lined armour
- crystal armour
- dragon-scale armour
- clockwork armour
- patchwork scrap armour made from pot lids
- barrel armour

**Parts:**
- pauldrons
- spiked pauldrons
- gorget
- breastplate
- vambraces
- bracers
- gauntlets
- greaves
- sabatons
- tassets
- helm
- great helm
- horned helmet
- winged helmet
- open-faced helmet
- skull helmet
- bucket helmet
- pot helmet
- crown
- circlet
- war mask

### Clothing `#clothing`

**Garments:**
- tunic
- jerkin
- doublet
- surcoat
- tabard with heraldry
- robe
- hooded cloak
- cape
- poncho
- shawl
- toga
- kilt
- sarong
- loincloth
- trousers
- breeches
- leggings
- skirt
- petticoat
- apron
- smock
- coat
- greatcoat
- duster coat
- trench coat
- waistcoat
- corset
- bodice
- sash
- belt with pouches
- bandolier
- harness
- scarf
- bandana
- hood

**Hats:**
- wide-brimmed hat
- pointed wizard hat
- witch hat
- tricorn
- bicorn
- top hat
- bowler
- beret
- beanie
- straw hat
- feathered cap
- turban
- veil

**Footwear:**
- boots
- knee-high boots
- sandals
- clogs
- bare feet
- slippers
- mittens

**Accessories:**
- gloves
- jewellery
- amulet
- pendant
- earrings
- nose ring
- bone necklace
- tooth necklace
- feathers in hair
- ribbons
- bows
- buttons
- patches
- embroidery
- fur trim
- tassels

### Fabric and condition

- ragged
- tattered
- patched
- moth-eaten
- muddy hem
- singed
- blood-stained (not kids)
- pristine
- embroidered with gold thread
- silk
- velvet
- linen
- burlap
- wool
- knitted
- fur
- leather
- quilted
- layered
- flowing
- billowing

---

## 17. Weapons

`#weapon`

### Spears and polearms `#spear`

**Types:**
- spear
- short spear
- boar spear with crossbar
- war spear
- javelin
- throwing spear
- pilum
- trident
- harpoon
- lance
- pike
- halberd
- glaive
- guisarme
- bardiche
- partisan
- ranseur
- spetum
- bill hook
- poleaxe
- naginata
- yari
- sovnya
- fork spear
- pitchfork
- fishing spear
- bamboo spear
- bone-tipped spear
- obsidian-tipped spear
- flint spear
- iron spear
- bronze spear
- crystal spear
- glowing rune spear
- lightning spear
- fire spear
- frost spear
- serpent-headed spear
- dragon-tooth spear
- bent rusty spear
- spear wrapped in leather and feathers
- spear with a tattered pennant

**Spear details:**
- leaf-shaped blade
- barbed head
- double-ended spear
- serrated edge
- tassel below the head
- crossbar lugs
- leather grip wrapping
- iron butt spike
- carved shaft
- painted bands
- bound with twine
- skull trophy tied on

### Swords `#sword`

- shortsword
- longsword
- broadsword
- bastard sword
- greatsword
- claymore
- zweihänder
- falchion
- scimitar
- sabre
- cutlass
- rapier
- estoc
- katana
- wakizashi
- tachi
- dao
- jian
- gladius
- spatha
- khopesh
- kopis
- machete
- cleaver sword
- flamberge (wavy blade)
- serrated sword
- sword with a broken tip
- rusty sword
- runic sword
- crystal sword
- bone sword
- wooden practice sword
- toy wooden sword `#kids`

### Axes and hammers

**Axes:**
- hand axe
- hatchet
- battle axe
- double-bitted axe
- great axe
- bearded axe
- dane axe
- throwing axe
- tomahawk
- woodcutter's axe
- pickaxe

**Hammers and clubs:**
- war hammer
- maul
- sledgehammer
- mace
- flanged mace
- morning star
- flail
- club
- spiked club
- cudgel
- shillelagh
- knobkerrie
- tetsubo
- giant bone club
- tree-trunk club

### Daggers and small blades

- dagger
- stiletto
- dirk
- kris
- kukri
- tanto
- sai
- push dagger
- throwing knives
- sickle
- kama
- claw blades
- bone knife
- glass dagger
- curved ritual knife

### Ranged

- shortbow
- longbow
- recurve bow
- composite bow
- crossbow
- hand crossbow
- repeating crossbow
- sling
- slingshot `#kids`
- blowgun
- boomerang
- bolas
- throwing stars
- chakram
- arquebus
- musket
- flintlock pistol
- blunderbuss
- hand cannon
- ballista
- catapult
- trebuchet
- cannon

### Magic weapons and focuses `#magic`

- wizard staff
- gnarled wooden staff
- crystal-topped staff
- bone staff
- serpent staff
- wand
- orb
- spellbook
- grimoire
- tome on a chain
- talisman
- totem
- ritual dagger
- scythe
- reaper scythe
- sceptre
- rod
- censer
- holy symbol
- lantern of souls

### Sci-fi `#scifi`

- laser rifle
- plasma pistol
- energy sword
- railgun
- blaster
- stun baton
- gravity hammer
- shield emitter
- drone launcher

### Weapon condition and decoration

- rusty
- chipped
- notched blade
- battle-worn
- freshly forged
- polished
- gleaming
- ornate
- gilded
- inlaid with gems
- engraved runes
- glowing runes
- wrapped grip
- bone handle
- antler handle
- dragon-head pommel
- skull pommel
- crude and makeshift
- improvised from scrap
- ceremonial
- elegant
- brutal
- jagged
- cursed with dark smoke
- blessed with holy light

---

## 18. Shields, tools and gear

### Shields `#shield`

- round shield
- buckler
- kite shield
- heater shield
- tower shield
- pavise
- targe
- hoplon
- scutum
- wooden plank shield
- hide shield
- turtle-shell shield
- pot-lid shield
- spiked shield
- shield with painted emblem
- shield with a dragon crest
- shield with a sun crest
- dented shield
- shield with arrows stuck in it

### Tools `#tool`

- hammer
- anvil
- tongs
- saw
- chisel
- pickaxe
- shovel
- hoe
- rake
- scythe
- sickle
- pitchfork
- fishing rod
- net
- lantern
- torch
- rope coil
- grappling hook
- lockpicks
- spyglass
- compass
- map
- quill and ink
- magnifying glass
- hourglass
- sextant
- bellows
- cauldron
- mortar and pestle
- loom
- spinning wheel
- broom
- bucket
- watering can
- wheelbarrow
- paint palette and brushes

### Adventuring gear

- backpack
- satchel
- bedroll
- tent
- waterskin
- rations
- canteen
- climbing pick
- crowbar
- trap kit
- caltrops
- bear trap
- healing kit
- bandages
- quiver of arrows
- bag of holding
- pouch of coins

---

## 19. Items, loot and props

`#item` `#prop` `#loot`

### Potions and alchemy

- round potion flask
- tall thin vial
- heart-shaped bottle
- skull-shaped bottle
- corked bottle with bubbling liquid
- glowing red health potion
- blue mana potion
- green poison
- purple mystery potion
- swirling rainbow elixir
- potion with tiny floating stars
- alchemy set
- retort
- alembic
- distillation coils
- jars of specimens (not for kids)
- herb bundles
- crystals
- powder pouches

### Treasure

- gold coins
- coin pile
- treasure chest (wooden, iron-banded, golden, ornate, mimic)
- gem pile
- ruby
- emerald
- sapphire
- diamond
- amethyst
- crown
- tiara
- ring
- signet ring
- amulet
- goblet
- chalice
- jewelled dagger
- golden idol
- relic
- ancient artefact
- crystal ball
- magic mirror
- music box
- pocket watch
- key (skeleton key, golden key, rusty key, crystal key)
- scroll
- sealed letter
- treasure map
- book of spells

### Containers

- barrel
- crate
- sack
- basket
- chest
- jar
- urn
- amphora
- pot
- bucket
- trunk
- coffin (not for kids)
- bird cage
- lantern cage

### Furniture-ish props (more in section 25)

- table
- chair
- stool
- bench
- shelf
- cupboard
- bed
- throne
- lectern
- altar
- statue
- signpost
- well
- cart
- fence
- lamp post
- market stall
- tent

### Kid-friendly items `#kids`

- toy blocks
- teddy bear
- rubber duck
- kite
- balloon
- spinning top
- yo-yo
- toy boat
- toy train
- crayons
- paint pots
- birthday cake
- present box
- party hat
- star wand
- magic hat with a rabbit
- treasure map with a big X

---

## 20. Food and drink

`#food`

### Medieval and fantasy

- roast chicken
- leg of meat
- loaf of bread
- cheese wheel
- apple
- pear
- grapes
- stew in a bowl
- porridge
- meat pie
- sausage links
- fish on a stick
- mushroom skewers
- honey pot
- jar of jam
- tankard of ale
- wine bottle
- goblet of wine
- milk jug
- water flask
- herbal tea
- elven waybread
- dwarven ale keg
- glowing fairy berries
- dragon egg omelette
- goblin stew with suspicious bits (comic)

### Sweets and kids `#kids`

- cupcake
- cookie
- donut
- lollipop
- candy cane
- ice cream
- popsicle
- cake slice
- macaron
- gummy bears
- chocolate bar
- pancake stack
- waffle
- strawberry
- watermelon
- banana
- cherries
- pizza slice
- burger
- fries
- sushi
- dumplings
- bento box

### Food style phrases

- glossy
- steaming
- freshly baked
- juicy
- crumbly
- melting
- sprinkle-covered
- frosting swirl
- cartoon food with cute faces

---

## 21. Materials and surface textures

`#material` `#texture`

### Stone and earth

- cobblestone
- flagstone
- rough-hewn stone
- dressed stone blocks
- dry-stone wall
- fieldstone
- slate
- marble
- granite
- sandstone
- limestone
- obsidian
- basalt columns
- volcanic rock
- mossy stone
- cracked stone
- carved runestone
- brick (red, yellow, old crumbling)
- adobe
- mud brick
- clay
- terracotta
- plaster
- stucco
- wattle and daub
- rammed earth
- packed dirt
- gravel
- sand
- mud

### Wood

- oak
- pine
- birch
- walnut
- driftwood
- weathered planks
- rough-sawn timber
- half-timber
- log
- bark
- carved wood
- painted wood
- charred wood
- rotting wood
- bamboo
- wicker
- woven reeds
- thatch

### Metal

- iron
- wrought iron
- cast iron
- rusty iron
- steel
- polished steel
- brushed steel
- bronze
- brass
- copper
- verdigris copper
- gold
- silver
- pewter
- tin
- chrome
- hammered metal
- riveted plates
- corrugated iron
- chain links
- filigree

### Organic and fabric

- leather
- cracked leather
- fur
- feathers
- scales
- chitin
- bone
- ivory
- horn
- shell
- coral
- moss
- lichen
- vines
- roots
- mushroom caps
- slime
- wax
- honeycomb
- wool
- felt
- linen
- silk
- velvet
- burlap
- canvas
- rope
- paper
- parchment
- cardboard

### Magic and odd

- crystal
- glowing crystal
- amethyst geode
- ice
- frosted glass
- stained glass
- glass
- enchanted glowing runes
- starlight material
- lava
- living flesh (horror)
- candy and gingerbread
- cloud material
- jelly
- soap bubble
- liquid metal

### Finishes

- matte
- glossy
- satin
- polished
- worn
- weathered
- sun-bleached
- peeling paint
- chipped enamel
- lacquered
- varnished
- oiled
- dusty
- grimy
- sooty
- wet
- frosted
- snow-covered
- moss-covered
- vine-covered
- barnacle-encrusted

---

## 22. Buildings by type

`#building`

### Homes

- cottage
- thatched cottage
- stone cottage
- log cabin
- hut
- mud hut
- roundhouse
- longhouse
- yurt
- tent
- tipi-style hide tent
- treehouse
- burrow home in a hillside
- hobbit-hole-style round door home (describe it)
- mushroom house
- teapot house
- shoe house
- boot house
- shell house
- gourd house
- pumpkin house
- gingerbread house
- igloo
- stilt house
- houseboat
- lighthouse keeper's cottage
- farmhouse
- manor
- villa
- townhouse
- terrace row
- tenement
- tower house
- witch's crooked house
- wizard tower
- hermit's shack
- fisherman's hut
- shepherd's hut
- caravan / vardo wagon home

### Village and town

- tavern
- inn
- pub with a hanging sign
- blacksmith forge
- general store
- bakery
- butcher's shop
- apothecary
- alchemist's shop
- magic shop
- bookshop
- tailor
- cobbler
- jeweller
- toy shop
- candle maker
- bank
- town hall
- guildhall
- market hall
- market stall
- fountain square
- well
- windmill
- watermill
- granary
- barn
- stable
- chicken coop
- pigsty
- greenhouse
- bakehouse
- brewery
- winery
- sawmill
- tannery
- pottery kiln
- dock
- pier
- boathouse
- fish market
- harbour master's office
- lighthouse
- clock tower
- bell tower
- school
- library
- observatory
- post office
- jail
- stocks
- gallows (not kids)
- graveyard
- chapel
- church
- temple
- shrine
- monastery
- abbey
- cathedral

### Military and royal

- castle
- keep
- fortress
- citadel
- watchtower
- guard tower
- gatehouse
- barbican
- curtain wall
- palisade
- wooden fort
- motte-and-bailey
- barracks
- armoury
- training yard
- archery range
- siege camp
- war tent
- outpost
- palace
- throne room exterior
- royal gardens
- tournament grounds

### Monster and evil

- goblin camp
- orc war camp
- kobold warren entrance
- troll bridge
- dragon's lair entrance
- necromancer tower
- dark lord's citadel
- haunted mansion
- abandoned asylum (not kids)
- witch's hut on chicken legs (folk-tale)
- cultist temple
- bandit hideout
- pirate cove
- smuggler's den
- spider-infested ruin

### Fantasy and magic

- elven tree city
- floating island castle
- crystal tower
- mage academy
- portal gate
- sky temple
- cloud palace
- underwater dome city
- coral palace
- giant's house with oversized door
- fairy ring house
- toadstool village
- glowing mushroom grotto home
- dwarven mountain hall gate
- runic forge

### Sci-fi and modern `#scifi`

- space station module
- habitat dome
- landing pad
- colony prefab
- research lab
- bunker
- factory
- warehouse
- power plant
- wind turbine
- solar farm
- radio tower
- gas station
- diner
- skyscraper
- apartment block
- shop front
- neon arcade
- cyberpunk street stall
- robot workshop

### Kids' buildings `#kids`

- castle with pastel turrets
- bakery shaped like a cake
- fire station
- police station
- hospital
- school
- zoo entrance
- ice cream parlour
- toy shop
- pet shop
- farm barn
- lighthouse
- treehouse with a rope ladder
- bird house
- dog kennel
- playground
- carousel
- circus tent
- train station

---

## 23. Architectural styles

`#architecture`

- medieval European
- Tudor half-timbered
- Gothic
- Romanesque
- Norman
- Viking / Norse
- Celtic
- Scottish highland
- English countryside
- Bavarian alpine
- Scandinavian
- Slavic wooden
- Russian onion-dome
- Byzantine
- Moorish
- Ottoman
- Persian
- Arabian desert
- Egyptian
- Mesopotamian ziggurat
- Greek classical
- Roman
- Japanese feudal
- Chinese imperial
- Korean hanok
- Southeast Asian stilt
- Khmer temple
- Mayan
- Aztec
- Incan stonework
- African mud-brick (Sahelian)
- Polynesian
- Australian outback homestead
- Queenslander
- colonial
- Victorian
- Georgian
- art nouveau
- art deco
- Bauhaus
- brutalist
- modernist
- mid-century modern
- cyberpunk
- solarpunk
- steampunk
- dieselpunk
- post-apocalyptic scrap
- shanty town
- favela
- wild west frontier
- pirate
- elven organic flowing
- dwarven monumental angular
- goblin ramshackle
- orcish crude spiked
- fairy whimsical
- gnomish clockwork
- witchy crooked
- haunted Victorian
- underwater coral
- crystal
- floating
- tree-integrated
- cave-carved
- cliffside

### Shape and mood words for buildings

- crooked
- leaning
- tilted
- top-heavy
- squat
- cosy
- sprawling
- towering
- slender spires
- chunky
- toy-like
- ramshackle
- patched together
- overgrown
- abandoned
- ruined
- fortified
- grand
- humble
- welcoming
- ominous
- whimsical
- symmetrical
- asymmetrical
- stacked
- tiered
- domed
- spired
- turreted
- buttressed

---

## 24. Building parts (modular kit pieces)

`#modular` `#building`

These work best with "single isolated piece, straight-on front view, orthographic, plain white background, even lighting".

### Walls
- stone wall section
- brick wall section
- timber wall
- half-timbered wall
- plaster wall
- log wall
- palisade section
- fence section (picket, wattle, iron railing, rope)
- hedge
- wall corner
- wall with window
- wall with door
- crumbling wall
- castle battlement
- crenellations
- arrow slit

### Roofs
- thatched roof
- slate roof
- clay tile roof
- wooden shingle roof
- turf roof
- tin roof
- dome
- spire
- conical tower roof
- gable end
- dormer
- chimney
- skylight
- weather vane

### Doors and openings
- wooden plank door
- arched door
- round door
- iron-banded door
- double door
- castle gate
- portcullis
- trapdoor
- cellar door
- secret bookshelf door
- window (shuttered, leaded glass, round, arched, stained glass, barred)
- window box with flowers
- balcony
- awning

### Structure
- archway
- column
- pillar
- buttress
- beam
- staircase (stone, spiral, wooden, rope)
- ladder
- bridge (stone arch, rope, wooden plank, drawbridge)
- tower segment
- floor tile
- foundation
- steps
- porch
- veranda
- pergola
- gazebo

### Details
- hanging shop sign
- banner
- flag
- lantern on bracket
- torch sconce
- door knocker
- gargoyle
- statue niche
- ivy cluster
- flower pots
- barrels by the door
- crates
- woodpile
- water butt
- gutter and drainpipe

---

## 25. Interiors and furniture

`#interior`

### Rooms
- tavern common room
- kitchen
- bedroom
- attic
- cellar
- library
- study
- wizard's study
- alchemy lab
- throne room
- great hall
- dungeon cell
- armoury
- forge interior
- shop interior
- classroom
- nursery
- bathroom with wooden tub
- greenhouse interior
- chapel interior
- crypt
- treasure vault
- spaceship cockpit
- lab

### Furniture
- wooden table
- trestle table
- round table
- stool
- bench
- armchair
- rocking chair
- throne
- four-poster bed
- straw bed
- hammock
- crib
- wardrobe
- dresser
- chest of drawers
- bookshelf
- cabinet
- desk
- writing desk with candle
- lectern
- fireplace
- hearth with cooking pot
- stove
- oven
- sink
- washbasin
- bathtub
- rug
- tapestry
- painting
- mirror
- chandelier
- candelabra
- oil lamp
- bar counter
- shop counter
- display case
- workbench
- anvil
- weapon rack
- armour stand
- mannequin
- spinning wheel
- loom
- cauldron
- potion shelf
- globe
- telescope
- grandfather clock
- piano
- harp
- toy chest

---

## 26. Dungeons, caves and ruins

`#dungeon`

- stone corridor
- torch-lit hallway
- dungeon cell with chains (not kids)
- spiked pit trap
- pressure plate
- swinging blade trap
- rolling boulder
- collapsed passage
- underground river
- crystal cavern
- glowing mushroom cave
- lava cave
- ice cave
- spider-web tunnel
- bone-littered lair
- sewer tunnel
- catacombs
- crypt with sarcophagi
- ancient temple ruins
- overgrown ruins
- sunken ruins
- desert ruins half-buried in sand
- broken statue
- fallen column
- toppled idol
- ruined arch
- stone circle
- standing stones
- dolmen
- burial mound
- secret door
- lever puzzle
- treasure room
- boss arena
- throne of bones
- ritual circle with candles
- portal room
- mine shaft with rails and carts
- dwarven forge hall
- goblin warren
- kobold tunnels with trap wires

---

## 27. Scenery: biomes and landscapes

`#scenery` `#biome`

### Green
- meadow
- rolling hills
- farmland
- patchwork fields
- orchard
- vineyard
- grassland
- prairie
- savanna
- steppe
- deciduous forest
- autumn forest
- pine forest
- birch grove
- ancient oak forest
- enchanted forest
- fairy glade
- bamboo forest
- rainforest
- jungle
- cloud forest
- mangrove swamp
- bog
- marsh
- fen
- wetlands
- moor
- heath

### Dry and hot
- desert dunes
- rocky desert
- red desert
- Australian outback
- canyon
- mesa
- badlands
- salt flats
- oasis
- scrubland
- volcanic wasteland
- ash plains
- lava fields

### Cold and high
- tundra
- snowfield
- glacier
- frozen lake
- ice cliffs
- snowy pine forest
- alpine meadow
- mountain pass
- craggy peaks
- rocky foothills
- highlands
- fjord

### Water and coast
- beach
- tropical beach
- rocky shore
- sea cliffs
- sea stacks
- coral reef
- lagoon
- archipelago
- island
- river valley
- lake
- waterfall
- delta
- estuary
- tide pools

### Fantasy
- floating islands
- crystal forest
- mushroom forest
- candy land
- cloud kingdom
- upside-down forest
- giant flower field
- dead forest
- corrupted blighted land
- shadow realm
- fairy realm
- dream world
- elemental plane of fire
- elemental plane of water
- elemental plane of earth
- elemental plane of air
- underworld
- sky islands with waterfalls into nothing

### Kids' scenery `#kids`

- sunny meadow with flowers
- rainbow over hills
- friendly forest
- beach with sandcastle
- farm with a red barn
- park with a playground
- garden with vegetables
- night sky with a smiling moon
- underwater with bubbles
- snowy village

### Composition for scenery

- wide establishing shot
- panoramic landscape
- vista from a cliff
- winding path leading into the distance
- layered depth with foreground, midground and background
- parallax layers for a side-scrolling game background
- skybox panorama
- game level background
- tileable side-scroller background
- matte painting

---

## 28. Terrain, rocks and ground

`#terrain`

### Rocks
- boulder
- rock cluster
- mossy boulder
- cliff face
- rock arch
- rock spire
- stalagmites
- stalactites
- crystal cluster
- geode
- basalt columns
- pebbles
- scree
- rock wall
- rocky outcrop
- standing stone

### Ground textures `#texture`

Add "seamless tileable, top-down":

- grass
- dry grass
- clover
- moss
- dirt
- cracked earth
- mud
- puddles
- gravel
- sand
- wet sand
- snow
- ice
- cobblestone path
- flagstones
- wooden floorboards
- tiles
- forest floor with leaves
- pine needles
- lava rock
- swamp water
- shallow water
- deep water

### Terrain features
- hill
- mound
- crater
- ravine
- gorge
- chasm
- sinkhole
- cave entrance
- tunnel mouth
- cliff edge
- ledge
- plateau
- ridge
- valley
- riverbank
- dirt path
- stone path
- stepping stones
- footbridge

---

## 29. Plants, trees and flowers

`#plants`

### Trees
- oak
- ancient gnarled oak
- willow
- weeping willow
- birch
- pine
- spruce
- fir
- cedar
- redwood
- cypress
- palm
- coconut palm
- baobab
- banyan
- acacia
- eucalyptus
- gum tree
- jacaranda
- cherry blossom
- maple
- autumn maple
- apple tree
- dead tree
- burnt tree
- twisted tree
- hollow tree
- tree stump
- fallen log
- tree with a door
- crystal tree
- glowing tree
- floating tree
- giant mushroom tree
- candy tree
- topiary
- bonsai

### Bushes and ground plants
- shrub
- hedge
- bramble
- berry bush
- fern
- reeds
- cattails
- tall grass
- wheat
- corn
- pumpkins
- cabbages
- vegetable patch
- vines
- ivy
- lily pads
- cactus
- succulent
- aloe
- tumbleweed
- kelp
- seaweed
- coral

### Flowers
- rose
- tulip
- daisy
- sunflower
- poppy
- lavender
- bluebell
- buttercup
- foxglove
- lily
- lotus
- orchid
- dandelion
- clover flower
- forget-me-not
- violet
- marigold
- hibiscus
- cherry blossom
- wisteria
- waratah
- wattle
- bottlebrush
- carnivorous pitcher plant
- venus flytrap
- glowing moonflower
- crystal flower
- flower with a face `#kids`

### Mushrooms
- red spotted toadstool
- fly agaric
- chanterelle
- glowing blue mushrooms
- shelf fungus on a tree
- puffball
- mushroom ring
- giant mushroom
- mushroom cluster

---

## 30. Water features

`#water`

- pond
- lily pond
- stream
- babbling brook
- river
- rapids
- waterfall
- tiered waterfall
- hot spring
- geyser
- well
- fountain
- ornamental fountain
- birdbath
- canal
- moat
- dam
- waterwheel
- dock
- jetty
- pier
- stepping stones across a stream
- frozen pond
- swamp pool
- tide pool
- lagoon
- whirlpool
- magical glowing spring

---

## 31. Weather, time of day and seasons

`#weather` `#time`

### Weather
- clear sky
- fluffy clouds
- overcast
- light rain
- downpour
- thunderstorm
- lightning strike
- drizzle
- fog
- mist
- haze
- snowfall
- blizzard
- hail
- sleet
- wind-blown leaves
- sandstorm
- dust storm
- heat shimmer
- rainbow
- double rainbow
- aurora
- meteor shower
- falling stars
- ash fall
- embers in the air
- petals blowing
- dandelion seeds floating

### Time of day
- dawn
- sunrise
- morning
- midday
- afternoon
- golden hour
- sunset
- dusk
- twilight
- blue hour
- night
- midnight
- moonlit night
- starry night
- full moon
- crescent moon
- eclipse
- blood moon

### Seasons
- spring blossoms
- summer heat
- autumn leaves
- winter snow
- harvest time
- first frost
- spring thaw
- monsoon
- dry season

### Holidays and occasions `#kids`

- birthday
- Christmas
- Easter
- Halloween (cute)
- Lunar New Year
- Diwali lights
- harvest festival
- midsummer
- Valentine's
- Mother's Day
- back to school
- summer holidays

---

## 32. Vehicles, mounts and transport

`#vehicle`

### Mounts
- horse
- warhorse
- pony
- donkey
- camel
- elephant
- giant wolf
- giant lizard
- raptor
- griffin
- dragon
- giant bird
- giant beetle
- giant frog
- giant snail
- boar
- ram
- moose
- bear
- tiger
- unicorn
- pegasus

### Ground vehicles
- cart
- hay cart
- wagon
- covered wagon
- carriage
- stagecoach
- chariot
- rickshaw
- wheelbarrow
- handcart
- sledge
- dog sled
- mine cart
- siege tower
- battering ram
- steam tractor
- steam train
- bicycle
- penny-farthing
- motorbike
- car
- truck
- bus
- tank
- mech walker

### Water
- rowboat
- canoe
- kayak
- raft
- gondola
- barge
- fishing boat
- sailboat
- longship
- galleon
- pirate ship
- junk
- paddle steamer
- submarine
- bathysphere

### Air and space
- hot air balloon
- airship
- zeppelin
- glider
- biplane
- flying carpet
- broomstick
- sky ship
- rocket
- flying saucer
- space shuttle
- starfighter
- cargo freighter

### Kids `#kids`

- smiling train
- happy bus
- fire engine
- police car
- ambulance
- digger
- dump truck
- tractor
- rocket with a face
- submarine with portholes
- toy plane

---

## 33. Magic, VFX and effects

`#vfx` `#magic`

(Effects are hard to turn into 3D. Use them for concept art, icons, stickers and 2D.)

- fireball
- flame burst
- ice shards
- frost breath
- lightning bolt
- chain lightning
- wind swirl
- tornado
- earth spikes
- vine whip
- healing glow
- holy light beam
- shadow tendrils
- necrotic green smoke
- poison cloud
- arcane circle
- glowing runes
- summoning circle
- portal swirl
- teleport sparkles
- shield bubble
- force field
- explosion
- smoke puff
- dust cloud
- sparks
- embers
- magical particles
- fairy dust
- glitter
- bubbles
- hearts floating
- stars bursting
- musical notes
- speed lines
- impact burst
- slash trail
- energy aura
- power-up glow
- level-up burst
- coin sparkle
- treasure shine

---

## 34. UI, icons and game graphics

`#ui` `#icon`

### Icons
- inventory icon
- skill icon
- spell icon
- status effect icon
- buff/debuff icon
- achievement badge
- currency icon
- resource icon (wood, stone, gold, food, mana)
- map marker
- quest marker
- exclamation mark
- question mark
- heart
- star rating
- trophy
- medal
- ribbon

### UI elements
- button
- wooden button
- stone button
- parchment panel
- scroll banner
- ribbon banner
- frame border
- ornate frame
- health bar
- mana bar
- XP bar
- inventory slot
- dialogue box
- speech bubble
- title logo plate
- cursor
- crosshair

### Styles for UI
- flat vector UI
- fantasy RPG UI
- hand-painted UI
- pixel UI
- cartoon UI with chunky shapes
- clean mobile game UI
- glossy candy UI
- sci-fi holographic UI

### Game graphics
- loading screen art
- title screen
- splash art
- card art
- tile set
- sprite sheet
- portrait for dialogue
- character select portrait
- map
- world map
- dungeon map
- treasure map
- board game tile
- tabletop token
- miniature reference
- trading card frame

---

## 35. Stickers and the paint-play game

`#sticker` `#kids`

### Sticker style phrases

- die-cut sticker
- kiss-cut sticker look
- thick white border
- glossy vinyl sticker
- holographic sticker
- glitter sticker
- puffy sticker
- scratch-and-sniff style
- sticker with drop shadow
- sticker sheet
- emoji-style sticker
- badge sticker
- round sticker
- star-shaped sticker
- speech-bubble sticker
- reward sticker ("Great job!" "Super star!")

### Colouring and paint versions

- colouring book page
- thick outlines
- no shading
- large simple areas
- black line art on white
- dot-to-dot style (describe it)
- trace-the-lines style
- paint-by-numbers style with numbered areas
- simple shapes for toddlers
- more detailed for older kids

### Sticker set ideas
- farm animals
- jungle animals
- ocean friends
- bugs and garden
- dinosaurs
- dragons and castles
- fairies and flowers
- space and planets
- vehicles
- weather friends
- food friends
- fruit with faces
- emotions faces
- dress-up clothes and hats
- alphabet animals
- numbers with characters
- shapes with faces
- seasons
- holidays
- pets
- musical instruments
- sports balls
- tools
- hats
- shoes
- monsters (friendly)
- robots
- mermaids
- pirates
- knights
- princesses
- builders
- doctors
- chefs
- superheroes

### Paint-play game mechanics to draw for

- **Matching shapes:** sticker plus outline.
- **Before/after:** colourless line art, then the painted version, same seed.
- **Mix-and-match:** separate head, body and legs pieces.
- **Scene backgrounds:** big plain areas with sticker drop zones.
- **Layers:** sky, ground and props generated separately on plain white.

---

## 36. Themes, settings and genres

`#theme`

### Fantasy
- high fantasy
- low fantasy
- dark fantasy
- grimdark
- sword and sorcery
- fairy tale
- folk horror
- mythic
- cosy fantasy
- whimsical fantasy
- Arthurian
- Norse myth
- Greek myth
- Egyptian myth
- Japanese folklore
- Slavic folklore
- Celtic myth
- Australian bush legend

### Historical
- stone age
- bronze age
- ancient Rome
- ancient Egypt
- Viking age
- medieval
- renaissance
- age of sail
- wild west
- Victorian
- 1920s
- WW-era (handle with care)
- 1950s retro
- 1980s

### Sci-fi and other
- steampunk
- dieselpunk
- cyberpunk
- solarpunk
- atompunk
- biopunk
- space opera
- hard sci-fi
- post-apocalyptic
- zombie
- alien planet
- underwater colony
- toy world
- dollhouse world
- miniature world
- candy world
- dream world
- nightmare world
- inside a computer
- music world

### Kid-game settings `#kids`

- cosy village
- toy box adventure
- jungle adventure
- underwater kingdom
- space school
- dino park
- fairy forest
- cloud kingdom
- sweet shop world
- garden bug world

---

## 37. Mood and atmosphere words

`#mood`

- cosy
- warm
- inviting
- peaceful
- serene
- tranquil
- calm
- dreamy
- whimsical
- magical
- enchanting
- mysterious
- eerie
- spooky (kid-friendly scary)
- creepy
- ominous
- foreboding
- menacing
- grim
- bleak
- desolate
- lonely
- melancholic
- nostalgic
- hopeful
- triumphant
- epic
- heroic
- chaotic
- frantic
- tense
- playful
- silly
- joyful
- festive
- bustling
- lively
- sleepy
- quiet
- ancient
- sacred
- forbidden
- abandoned
- forgotten
- haunted
- cursed
- blessed
- radiant
- gloomy
- stormy
- fiery
- icy
- lush
- barren
- wild
- tamed
- regal
- humble
- rustic
- elegant
- gritty
- clean
- dirty
- cute
- adorable
- charming
- quirky
- weird
- surreal
- uncanny

---

## 38. Size, scale and shape language

`#shape`

### Scale
- tiny
- miniature
- pocket-sized
- small
- medium
- large
- huge
- gigantic
- colossal
- towering
- oversized weapon
- comically small hat
- giant compared to the trees
- size of a teacup
- palm-sized

### Shape language

This sets the personality of a design:

- **Round and circular:** friendly, safe, cute. `#kids`
- **Square and blocky:** sturdy, reliable, stubborn.
- **Triangular and spiky:** dangerous, aggressive, sharp. `#monster`
- **Long and thin:** elegant, sneaky, fragile.
- **Bottom-heavy:** stable, grounded, strong.
- **Top-heavy:** powerful, intimidating, comical.

Mix them, for example "round friendly body with small spiky horns", or "blocky stubborn dwarf with a round soft beard".

### Silhouette tips (great for games and 3D)

- strong silhouette
- instantly readable shape
- one big feature (huge hat, giant spear, oversized shield)
- clear negative space between arms and body
- distinct head shape

---

## 39. Ageing, wear and condition

`#condition`

- brand new
- pristine
- freshly painted
- shiny
- clean
- well-kept
- lived-in
- used
- worn
- scuffed
- scratched
- dented
- chipped
- cracked
- broken
- shattered
- splintered
- rotting
- rusted
- tarnished
- oxidised
- patina
- moss-grown
- vine-wrapped
- overgrown
- sun-bleached
- weather-beaten
- storm-damaged
- burnt
- scorched
- charred
- frozen
- waterlogged
- flooded
- half-buried
- collapsed
- ruined
- abandoned
- ancient
- crumbling
- repaired with mismatched planks
- patched with tin
- held together with rope
- makeshift
- improvised
- jury-rigged

---

## 40. Saying "don't" without a negative prompt

The klein and qwen Turbo profiles run at cfg 1, where `negative:` is ignored. Say what you **do** want instead:

| Problem | Write this instead |
|---|---|
| busy background | plain white background, nothing else in the image |
| cropped feet or head | full body, whole figure visible from head to toe, centred with space around |
| multiple characters | a single character, alone |
| text or watermark appearing | no text, no lettering, clean image |
| blurry | sharp focus, crisp clean details |
| harsh shadows (bad for 3D) | soft even lighting, no cast shadows |
| scary for kids | friendly, gentle, smiling, soft rounded shapes |
| too realistic | stylised cartoon illustration, simple shapes |
| too cartoony | realistic detailed rendering, natural proportions |
| extra limbs or fingers | simple clear anatomy, two arms, hands holding the spear clearly (both models are decent here already) |
| object floating | standing on the ground / resting on a flat surface |
| perspective distortion | orthographic view, straight-on |
| dark muddy image | bright, well-lit, clean colours |

---

## 41. Example prompts (copy and adapt)

Each block below is a complete prompt-file body. Paste it under the `---` in a copy of TEMPLATE.txt.

### Characters with spears `#spear` `#character`

**Angry kobold spearman (3D-ready):**
```
A stylised game character concept of a furious kobold spearman, scaly rust-orange
skin, small curled horns, bared needle teeth and narrowed yellow eyes, patched
leather armour and a bent iron-tipped spear held across his body, standing
facing the viewer in a neutral A-pose, full body, plain white background, soft
even lighting, clean readable silhouette.
```

**Hoplite (painterly):**
```
A painterly fantasy illustration of a bronze-armoured hoplite with a long spear
and a round shield painted with a red sun, crested helmet, determined steely gaze,
battle stance, three-quarter view, golden hour light, warm earthy palette.
```

**Frog warrior (cute):**
```
A cute cel-shaded illustration of a small frog warrior with a reed spear and a
lily-pad shield, acorn-cap helmet, brave little smile, standing proudly on a
pebble, plain white background, bright greens and warm browns, bold outlines.
```

**Tribal huntress (concept art):**
```
Concept art of a tall lizardfolk huntress with a bone-tipped spear decorated with
feathers and beads, painted tribal markings, calm predatory gaze, crouched in
tall reeds at dusk, cool teal and amber palette, rough painterly brushwork.
```

### Angry faces and monsters `#angry` `#monster`

**Troll portrait:**
```
A close-up portrait of an enraged cave troll roaring, mossy grey-green hide,
jutting tusks, warty nose, tiny furious eyes under a heavy brow, spittle flying,
dramatic low-angle torchlight, dark fantasy concept art.
```

**Orc expression sheet:**
```
A character expression sheet of the same orc chieftain shown six times: angry
scowl, war cry, sneer, menacing grin, battle-crazed laugh and grim determination,
bust portraits in a 3x2 grid, plain light grey background, consistent design.
```

**Spider (3D-ready):**
```
A giant cave spider monster, glossy black chitin with glowing violet markings,
eight red eyes, dripping fangs, legs spread in a menacing stance, front view,
whole body visible, plain white background, soft even lighting, matte surfaces.
```

**Gargoyle (cute):**
```
A grumpy but adorable little stone gargoyle with tiny bat wings, crossed arms and
an exaggerated pout, chubby round body with small spiky horns, chibi proportions,
sitting on a plain white background, soft clay-render style, pastel grey and lilac.
```

### Fairies and soft watercolour `#fairy` `#watercolour`

**Bluebell fairy:**
```
A delicate soft watercolour illustration of a tiny bluebell fairy asleep inside a
drooping bluebell flower, translucent dragonfly wings, petal dress, rosy cheeks,
loose wet-on-wet washes with gentle bleeding edges, pale lavender, mint and blush
pink, fine ink linework, lots of white paper showing, dreamy storybook style.
```

**Mushroom fairy:**
```
A whimsical gouache illustration of a mushroom fairy sitting on a red spotted
toadstool, holding a dandelion-seed staff, fireflies glowing around her, twilight
forest glade, soft warm light, muted greens and glowing yellows, children's picture
book style.
```

**Fairy knight:**
```
A charming watercolour and ink drawing of a fairy knight in acorn-cap armour riding
a fluffy bumblebee, tiny thorn lance, brave little expression, flying over
buttercups, soft pastel palette, plain white background.
```

### Kids' stickers and colouring pages `#sticker` `#kids`

**Sticker:**
```
A cute die-cut sticker of a smiling baby dragon hatching from a spotted egg, big
sparkly eyes, chubby round body, tiny wings, thick white border, bold rounded black
outlines, flat bright cheerful colours, isolated on a plain white background.
```

**Matching colouring page** (same seed as the sticker above):
```
A simple children's colouring page line drawing of a smiling baby dragon hatching
from a spotted egg, big eyes, chubby round body, tiny wings, thick clean black
outlines only, no shading, no colour, large open areas to colour in, plain white
background.
```

**Sticker sheet:**
```
A sticker sheet of eight cute fruit characters with happy faces: strawberry,
banana, orange, watermelon slice, grapes, pineapple, cherry pair and kiwi, each
with a thick white border, bold outlines, flat bright colours, evenly spaced on a
plain white background.
```

**Dress-up pieces:**
```
A set of separate dress-up sticker pieces for a paper doll game: a pirate hat, a
crown, a wizard hat, a fairy wand, a superhero cape and a pair of rain boots,
each item isolated with space between them, thick white borders, flat cheerful
colours, plain white background.
```

### Buildings `#building`

**Tavern (3D-ready):**
```
A stylised game environment asset of a crooked two-storey medieval tavern with
half-timbered walls, a sagging mossy thatched roof, a stone chimney, a hanging
wooden sign shaped like a tankard and barrels by the door, isolated on a plain
white background, three-quarter view from slightly above, whole building visible
including its base, hand-painted textures, soft even daylight.
```

**Wizard tower:**
```
A tall leaning wizard tower made of mismatched stone, with a conical purple slate
roof, glowing round windows, a telescope poking out of the top and ivy climbing
the walls, isolated on plain white, three-quarter view, whimsical fantasy style,
soft even lighting.
```

**Mushroom house (kids):**
```
A cute toy-like mushroom house with a red spotted cap roof, a round green door,
little round windows with flower boxes and a winding pebble path, isolated on a
plain white background, soft 3D clay-render style, bright cheerful colours.
```

**Kobold warren entrance:**
```
A kobold warren entrance carved into a rocky hillside, crooked wooden support
beams, hanging bones and trinkets, a crude spiked barricade and two torches, three-
quarter view, isolated on plain white, hand-painted game asset style.
```

**Modular wall:**
```
A single modular castle wall section with crenellations and an arrow slit, grey
weathered stone blocks with moss in the cracks, straight-on front view,
orthographic, plain white background, flat even lighting, game asset.
```

**Dwarven gate:**
```
A massive dwarven mountain gate carved into a cliff face, angular geometric
patterns, two giant stone guardian statues holding hammers, glowing rune lines,
low angle, dramatic scale, cool stone greys with warm forge-orange light from the
doorway, epic fantasy concept art.
```

### Scenery `#scenery`

**Enchanted forest:**
```
A wide establishing shot of an enchanted forest clearing at dawn, giant ancient
oaks with glowing blue mushrooms at their roots, mist drifting over a mossy
stream, shafts of golden light through the canopy, painterly fantasy matte
painting, lush greens and soft golds.
```

**Side-scroller background:**
```
A side-scrolling game background of rolling green hills with a distant castle,
fluffy clouds and a winding dirt road, flat layered parallax style with clear
foreground, midground and background layers, bright cheerful cartoon colours.
```

**Outback scene:**
```
An Australian outback scene at sunset, red desert earth, spinifex grass, a lone
gum tree and a weathered tin-roofed homestead, huge orange sky, long shadows,
painterly illustration, warm red and violet palette.
```

**Rock cluster (3D-ready):**
```
A single mossy boulder cluster with three rocks of different sizes and small ferns
growing between them, isolated on a plain white background, three-quarter view
from slightly above, soft even lighting, stylised hand-painted game asset.
```

**Seamless texture:**
```
A seamless tileable texture of a mossy cobblestone path, top-down flat view, even
lighting, no perspective, realistic detail, muted greys and greens.
```

### Props and items `#item`

**Potion set:**
```
A game inventory icon set of six potions in different shaped glass bottles: red
health, blue mana, green poison, gold luck, purple invisibility and rainbow
mystery, each glowing softly, slight three-quarter angle, bold outline, plain
dark background, readable at small size.
```

**Mimic chest:**
```
A wooden treasure chest mimic with a lolling tongue and rows of jagged teeth
inside the lid, iron bands and a broken padlock, gold coins spilling out, three-
quarter view, isolated on plain white, stylised game asset, soft even lighting.
```

**Spear rack:**
```
A weapon rack holding five different spears: a boar spear, a trident, a halberd,
a bone-tipped javelin and a glowing rune spear, front view, plain white
background, hand-painted fantasy game art style.
```

### Mixing styles (experiments)

- the same subject as a linocut print, as a plush toy, as pixel art, and as an oil painting
- a tavern as a gingerbread house
- a dragon made of origami paper
- a goblin rendered as a vintage tin toy
- a castle as a sandcastle on a beach
- a forest in the style of a stained-glass window
- a knight as a wooden chess piece
- a monster as a knitted crochet doll
- a fairy as a porcelain figurine
- a spear as an ornate museum artefact on a stand

---

*Add your own discoveries at the bottom. Note which model gave the better result (klein or qwen) and the seed, so you can reproduce it.*

## My discoveries

- 
