# Changelog

All notable changes to **BIOTOP / BioTop Studio** (*Stwarzarka / Stwarzanie Organiczne*) are documented in this file.

## [v1.8.1] — 2027-01-02

### Added
- **Joints that click: Calyx and Smooth calyx.** Three petals of one part go deep between three petals of the other, and their sides lean by 4 degrees, so the last push wedges them together: push until the second click. After the first one the parts still come apart. They fit in one position only, dots show which. Four pairs cut by the program (branches of 19-27 mm, PLA) were printed upright and could not be pulled apart by hand; a flattened branch of 60 × 22 mm came apart only with pliers. In a whole small tree, where one part has joints in several directions and not all of them print upright, they hardly clicked and one was loose: such a joint needs glue, and the program names it before printing. No force has been measured. Other shapes are computed and not printed yet, and the program says so at the joint.
- **The cup that holds the tip of a branch during printing comes off by hand:** a wider gap, thinner bridges, open on two sides. In the first print the cups had to be torn off; the new ones are not printed yet.
- **A joint made for the section it stands in:** round and flat branches, legs, thicker beams. Petals follow rules taken from the round calyx, and the program measures how soft every joint came out. Thin tops and plates are usually still glued, each with its reason and a hint what would help.
- **The program proposes where to divide** before it divides: up to three layouts, each place with its reason. Move, add or remove a place, then divide (`POST /api/split/proposals`, MCP `biotopo_propose_cuts`). Dividing runs in the background and can be asked about (`biotopo_split_progress`).
- **Parts stand on the bed with the joint upright,** on small stands that are snapped off. When a part has joints at both ends, the program warns before printing.

### Fixed
- **The whole force of the list is computed after an AI designed the thing.** A seat may come out narrower than drawn, and then its pressure gave 247 kg instead of the listed 400 kg and the verdict stayed “Undecided”. When the force stands in its right place and is only too small, the program sets it to the list after the build and before the check, and says so in one sentence. It never lowers a force; where the place or direction is not clear, or the user changed the loads, the button asks as before.
- **A provider that cuts its own answer off is told plainly.** When a safety filter stopped a design (often a false alarm), the program took the words that came instead for a broken design and lost minutes on a “repair”. Now it says “The provider of the AI cut its answer off” with “Try once more” and “Change the AI”. Nothing is asked again by itself and the description is never reworded to get past the filter.
- **The MCP server asks for its password on every way over the network.** With `BIOTOPO_MCP_TOKEN` set, `--transport sse` used to let everybody in; now it asks like `streamable-http`. Without a token both listen on this computer only and refuse another address at the start, with the reason.
- **The API key is no longer accepted in the address (`?api_key=...`)**, because it stays in the history of the browser and in logs. Use the header `X-API-Key` or `Authorization: Bearer`.
- **The installation no longer depends on `numba`.** It makes the check quicker, and where it cannot be installed (Windows, macOS, Linux, Docker) the program now installs all the same, says so, and gives the same numbers more slowly.
- **Without an AI the program says what it cannot design.** For a thing it has no pattern for (a ladder, a stem of a bicycle) it used to give back the example bracket with the description changed, without a word. Now it refuses in one sentence and points to “My chat”; the project on the screen stays. The same in the Atlas, the classic Studio, the API, the loop and the command line.
- **A true number of MCP tools (39) everywhere in the papers**, counted by a test; the note about missing thin cladding is gone. Tests no longer need `bash` on Windows, and CI reads the modules of the Atlas too.
- A clamp around a tube is no longer taken for a hand or a foot on a tiny patch; “Strengthen” says what to do with a form grown from forces; the line of “Flex” is no longer shown twice.

## [v1.8.0] — 2027-01-01

### Added
- **The check is about one and a half times quicker, with the same numbers:** it tries how many cores help on this computer at this moment and keeps one free for the screen (`BIOTOPO_CHECK_THREADS` sets the most by hand; `numba` now comes with the program, about 200 MB on the disk, without it the check goes the former, slower way). Two chairs, a table and a timber hall: 1.5–1.7 times quicker, 1 GB of memory more for the hall; every number agrees with the former one to at least nine digits and does not depend on the number of cores. No limit, tolerance or grid was changed.
- **The Studio of the Atlas on one screen:** words and imagination in the middle under the body, material and forces on the left, patterns and build on the right, all 32 materials with a sentence at each. MorfoPilot says what the verdict and the notes of the program mean and does simple requests without an AI. Three calm palettes, a quietly living ground, force lines that flow through the body after a real check. A building shows metres and tonnes.
- **The critic corrects, not only tells:** he sees the mass, the deflection and the smallest factor of every part, and gives up to eight exact corrections (`fixes`: slim, thicken, ends, move, remove, add, plate, opening, soften, undo). The program carries them out itself within seconds; every other part stays to the letter, twins change together, and what cannot be done is named. The whole form is drawn anew only when the critic says that the idea is wrong (`redraw`) or the user gives a hint. A corrected round stays only when it is no worse; the critic remembers what his advice brought. The first body that meets the required strength stays also with a mark a little lower, and no mark buys back a requirement that was met. The critic answers in the language of the user in every round, and warns of tipping over only when the check of the finished body says so. In “Opinion” the same corrections are buttons (`POST /api/ai/mend`).
- **The one who creates and the one who judges have their own model and their own time to think** (`critic_effort`), remembered on the screen.
- **A building is anchored in a foundation with one button:** when a building tips over, slides or its feet pull, the notice offers “Anchored in a foundation” (`loads.founded`). The verdict then says as an assumption what moment and forces the foundation has to take; the program does not size it. Only the user can say so, not an AI. Without it the verdict stays undecided.
- **The rounds finish what they began:** within 10% of the need a round mends exactly the place the verdict names, with a little in hand; the mass of a building is told in tonnes, not in grams of its model.
- **The making can be watched:** forces, curves of the design, the field of stresses, the body, and every round of “Develop further”, to which one click goes back.
- **A bold form is asked for its silhouette and its beauty** (one gesture, limbs that taper, whole edges), and the critic marks the form on its own. Below 71% of imagination the words for the AI are as before.
- A touched plate really gets thicker or thinner (the program used to say so and change nothing).
- **Gardener's Touch and Flex (Atlas; idea and first version: Antigravity):** touch a branch or a plate and make it thicker, slimmer or its joints softer, without an AI; twins change together and stay twins, the body is checked as always (`/api/atlas/touch`). Works with a finger and from the keyboard. “Undo touch” belongs to that very body, never to another project. “Flex” shows quietly how the body bends under its load, with the true millimetres and how many times they are enlarged.
- **The Garden (Atlas), in place of the three variants:** one click grows four others from a finished thing, one after another, from the same forces and supports and without an AI: slender, strong, openwork and bold. A touch on two gives the next generation, the tree of generations goes back to any of them, and the first body comes back exactly as it was. A sketch says its weight and that its strength is not checked; the full check runs for the chosen one (`/api/garden`). A bracket that grew from its forces gets slender limbs from every support to the load, in a few seconds each. Bodies from files, moulds and buildings with a roof or walls are refused with the reason.
- **Better workmanship of forms from an AI, also at full imagination:** the idea stays, its execution is mended before the body is built. Rims and limbs follow the real edge of a plate, whose round corners the AI used to forget; an end that stops just before a part reaches it; openings leave the edge whole; a seat and a back get a soft edge turned away from the person (`edge_curl_mm`). An end that points at a part from afar is a question to the AI before the build. Sharp knees of legs become soft bends that still stand on their feet, a branch grows out along its limb, a root over a foot gets no lump, tips beside a notch are round, and limbs have no waves of the grid (`even_smoothing`). Things given to scale (a bench, a carport) get all of this too, two plates that make one leaf meet without a hole, and a bench that stands by itself has a low sole instead of drums. One sentence says what was mended.
- **“Light” means light:** when a request asks for lightness (light, slender, openwork, as light as…), the AI gets the usual masses of similar things and hears how a large thing gets truly thin plates; after the first check the program slims every part that has much to spare, also at full imagination, without moving an axis. A footbridge from an AI went from 10.8 t to 5.1 t and still holds. “Slightly bent” is not lightness.
- **Plates at a wall grow like the rest, at any imagination:** round ends instead of boards, limbs that widen towards them, and an exactly flat face where they touch the wall. Straight only on request.
- **Form from forces (`optimizer.method = "force_form"`):** a new way to a single solid part in a box, beside the former generators, which stay as they were. Every force is a load case of its own and the worst one leads, so forces that cancel in a sum still shape the part. The smallest thickness (`filter_radius_mm`) is a condition of the optimisation, not a repair afterwards. The body is a level surface of the found density with exactly the wanted volume; holes, sockets and empty zones are cut exactly. Planes of symmetry are found and used. It needs neither numba nor a graphics card. `volume_fraction` may go down to 0.01 for this method; the others keep 0.05. Handles, sockets and feet grow with the form (flat only at the washer, the hole and the support), and the walls of the box leave no sharp edges; a zone with `preserve_exact_thickness` keeps its exact shape and the program says so.
- **The program strengthens the weakest places itself (rounds):** one button at the verdict, `POST /api/rounds` (`GET /api/rounds/progress`, `POST /api/rounds/cancel`) or `biotopo_strengthen` in MCP. Each round makes weak rods and plates thicker, slims those with at least three times the needed factor, builds the body and runs the usual check; at most five rounds. The best body stays, never a worse one than at the start, and every round is one sentence with the factor and the mass before and after. Forces, load cases and the required factor are never touched; sizes of sections given by the user and the faces that carry things stay, the outer size changes by about a percent at most; left and right change together, and a sharp fork gets a softer transition (`bionic.joint_blend_mm`, empty by default). A body that holds is computed once more on a grid that sees its thinnest parts, when such a grid fits.
- The check tells the smallest factor of every rod and plate (`final_check.parts`).
- **A footbridge from an AI comes out whole:** a deck of 6 to 8 mm and slender railings in a model 1:20 are built and checked at their real thickness, like the roofs of buildings; they used to come out in shreds when the AI chose the archetype that the prompt names for bridges. Where that way is closed, the program raises what the grid would tear to the thinnest that comes out whole, counts that thickness and says so in one sentence. No glass is drawn any more between the posts of a bridge or a railing.
- **Thin roofs and walls of buildings have their real thickness.** In a building in scale a shell, wall or plate thinner than 1.5 cells of the body grid (26 cm in a hall of 40 m) used to be impossible; now 6 cm is 6 cm in the body, the weight and the files. The check computes such a building as thin shells and round ribs instead of cubes, with snow on every half, wind from four sides and wind lifting the roof, and it always computes buckling with a reserve for shells that are never perfect. What this check does not know is said and gives “Undecided”. Ribs drawn along a roof are lowered until nothing stands out above it. The command for the AI now asks for real thicknesses in buildings. Small things and older projects go the former way.
- **Sparing or generous (`bionic.material_purpose`, 0–1):** the program slims to the required factor, or leaves the material and makes fuller branches, softer joints and a thicker, rounder seat. Empty = as before. The slider always counts from the original project, so the old value gives the old body back; forces and the required factor never change.
- **The check of thin sheets is stricter:** material drawn twice counts once, a body weaker than its project, a slit between grid points or a missing second grid never pass, pins are no clamps, wind pushes and sucks at once, and the weakest place needs 25% more than the required factor, because the result at joints depends on the division into elements.
- **Rounds and the first fitting work for buildings with thin sheets:** every roof, wall and both ends of every bar on its own, down to sizes that can be built. A concrete hall from an AI went from 843 t, undecided, to 570 t that holds. Wind that a project only speaks of is told and never passes; a detached part is told; nothing stands out above a roof; a whole thin roof no longer gets false holes.
- **A large force on a tiny patch is named:** 560 N of a leaning back on 8 × 10 mm makes a weak place that real use does not have. The notice `force_on_small_patch` offers a real patch with one click and changes nothing by itself; screws, hooks, blades and pins are left alone.
- When forces of a project cancel each other and the check computes them only together, the program says so and offers separate load cases with one button.
- **How bold the form may be (Atlas):** “Calm / Lively / Full imagination” stands at the field of the description, is remembered and goes to the AI and into the command for a chat. At full imagination the program does not smooth, slim or thicken the form by itself: it calculates, says the truth about the strength and offers “Strengthen”.
- **Every step can be stopped (Atlas):** looking for forces, the AI, forces, form, seams, sketches, natural selection. The former body, its files, versions and parts come back. In the check only the check is given up. Asked between two steps, the stop is no longer lost.
- **“My settings” means all of them (classic Studio):** everything the tabs show goes with the request (`own_settings`), wins with the AI also after its answer, in the loop of corrections and after a chat. What could not stay is named with the reason (`changed_settings`, notice `setting_changed`). The mode is remembered. The auto mode is unchanged.
- **A new thing can start from settings (Atlas):** pattern and build, material and size, forces, description. What is not touched the AI chooses.
- **The Studio of the Atlas builds by itself after a change**, with a switch. Several quick changes make one build, a new one takes the place of the build under way, and for a body that takes over a minute the program says so.
- **Who creates is the first question of the start:** the AI in the program, or “My chat” with its three steps in sight.
- **From the classic Studio to the Atlas:** a sketch from forces, two versions side by side in one scale with their numbers, a person or a hand beside the body.
- **A body can be seen from below (Atlas):** turn it with the mouse or a finger, or pick “From below” in the views; the underside gets its own light.

### Changed
- The bright background of the Atlas is a light blue instead of a grey green. The scene of the classic Studio is navy blue for every project, as it was for a bracket in 1.5.1; rooms and gardens can still be chosen.

### Fixed
- **The AI designs and does not walk the disk:** Claude Code is called without tools and in an empty folder (only `Read` when pictures are sent), so a design no longer waits while it reads the source of the program. A number of the workmanship a hair past its range is moved to the limit and told, instead of losing the whole design; sizes, forces and supports are never moved. The one repair gets the whole former answer. The command for a single answer no longer speaks of iterations and agents, and it names the fields of the project; long thinking that does not end in time is asked again for a shorter one, so the user gets a design and not a message.
- **A dropped round no longer comes back.** When the program then wanted to compute the previous body more closely, it computed the dropped one and kept it, while it said that the previous one stays.
- **A round is dropped only when it really breaks something, and it says what.** A carport went from 0.92 to 2.22 of 2 and the program answered “this change did not help”: a quick search had taken a notch at the rim of a leaf for a hole. The search now looks again on finer cells, bending more within the usual limit is no harm, and a body that broke and does not any more stays. Every dropped round gives its reason: a hole, a piece that came off, too much bending, too little memory…
- **“Strengthen” no longer throws away a round that helps.** It took pinholes and slits for openings of the body, so a shelf that went from 2.34 to 2.90 of 3 came back to 2.34. Only openings that a person would see count now; a really closed one is still refused. After a round that was thrown away the next one also mends what that round showed, instead of the same thing again: the button alone brings the shelf to 4.46.
- **The example of the house with a bathroom gets a verdict.** It had nothing to stand on; its floor is its support now, and it holds.
- **Two examples hold with a real reserve:** the chair Bionik Max (thicker forks and an even seat, built more finely; 3.4 of 2 on a whole finer grid instead of 2.2 and falling) and the epoxy beam in its mould (wall of 3.2 mm; 4.0 of 2.5 instead of 2.7). Their forms stay.
- **“Holds once the feet are fixed”.** A thing that only stands, and is strong enough only while its feet cannot slide, now says this in the name of its verdict and is not green: on both screens, in the comparison, in the rounds, on the sheets and in the documentation card. The numbers of the check stay as they were.
- **“Holds” near the limit needs a finer grid.** Two small steps got “holds” with 2.10 of 2 and 2.51 of 2.5 at an inner corner, while finer grids showed 1.25 and 1.37. The program now reads every place close to the limit again on a clearly finer local grid, tells that number and the size of its cells, and says that the stress in a sharp corner grows with every finer grid. Usually this takes a few seconds; a body far from the limit is computed as before. Some older results change from “holds” to “undecided”. For a thing that only stands, the verdict also tells its factor when the feet can spread, if that is below the need.
- **The verdict no longer hangs on the free memory.** A grid made coarser because the memory was short never says “holds” where the usual grid might not; the verdict says that the memory was missing and what to do. The same holds for thin roofs and walls: divided more coarsely than usual, they need 1.44 times the required factors in stress and in buckling.
- **The rounds of the AI and the verdict say the same.** A round computes on a quick grid only while the answer is plain; a body close to the need gets the grid of the verdict, and “undecided” does not count as “meets the required strength”. When the finished body, built finer, comes out weaker than in its round, the program says so.
- **The work of a person is never overwritten by an older calculation.** A slider moved while the AI or the rounds work wins; the rounds wait beside it. “Save” cannot put a new thing into the project opened before.
- **When the program stops, the screen says so** and names the rounds saved on the disk; after a restart they can be taken back. The loop fits its grids to the free memory.
- **Bars of buildings with thin sheets have their whole section.** The grid used to cut them to 86–88% of the radius while the check computed them full. The check now measures the finished body and computes what is there. Build older buildings again.
- **A brittle material that would crack is “Undecided”**, and reinforced concrete says in the verdict that it counts on reinforcement, which the program does not size. Forces computed only together are named there as well.
- **The weight on a round plate is the one on the list:** the program took a leaf-like table for its whole box, so 30 kg of cups were computed as 24. Round corners and openings now count when the pressure is set.
- **Forces that cancel each other in one place no longer give “Holds”.** Two opposite forces at one point, computed at once (the usual setting), left almost no stress and a safety factor of 99. The verdict is now “Undecided”, with one button that computes them separately.

## [v1.7.0] — internal, first published with 1.8.0

### Added
- **Atlas, the new first screen (1.7):** description → forces to approve → building with its steps → body → “Change” in words → “Calculate” → verdict and notes → files. The program opens with it; the former screen with every function is at `/studio`, with a link both ways and the same project on both.
- `GET /api/atlas/body`, `/parts`, `/lines`, `/why`: the finished body as one small binary file, parts of a divided body, force lines that really run inside the body, and the story of the shape from the project and from measurements. `POST /api/atlas/rebuild`: size, material, settings and forces in one go.
- `keep_project` in `/api/ai/auto_generate` and `/api/ai/refine_model`: when the AI does not answer, the project stays as it was instead of being replaced by a template. An answer that comes after “Stop” is dropped.
- `active_operation.step` (`ai`, `forces`, `form`) says what the program does during a build. A load per square metre carries `area_m2`, so that the screen can say how many kilograms it is.
- **An ordinary chat makes and changes bodies (Atlas):** without keys and programs. BioTop gives a command, you paste it in ChatGPT, Gemini, Grok or Claude and bring the answer back; then the forces to approve and the build. It is the maker picked when no AI is connected. Answers with text around them or a cut end are read as far as they go, and the program says what to write in the chat when something is missing. API: `POST /api/atlas/chat/ask`, `/read` (never touches the project), `/build`.
- **Studio, the advanced view of the Atlas:** seven departments (bionics, forces, printing, moulds, view, ideas, who makes it), the usual settings first and the rest under “All settings”, one plain sentence at each. Changes wait and are built with one button. The former screen stays as Classic Studio (`/studio`).
- In the Atlas: a body from an STL, 3MF, OBJ or GLB file, a photo as a model for the description, views and pictures for agents (`POST /api/view`), closing the program, other files, film, cinema and data sheet.
- **New bodies on the first screen:** a chair, a hall of 20 × 40 m and a house on a tree, built and checked with this version (`leaf_chair`, `hall_leaf_veins`, `house_on_a_tree`), each with its forces in Polish and English. A click opens the very body in the picture. The former examples stay under “More examples”. The coral lamp now has the loads of a lamp (1 kg and a push), because under the former ones it fell over. `scripts/atlas_gallery.py` makes the files of the first screen.
- **The English screen is English to the end:** steps, notes and instructions of casting moulds (in the package too: `casting_instructions.txt`, `multi_part_mould_instructions.txt`), the whole command for an ordinary chat, and the sentences with which the program refuses. The Polish chat command did not change. New fields beside the old ones: `formwork_report.warnings_said`, `casting_steps_said`, `fill_name_en`, `message_en`, `verdict_en`.
- Snow has its arrows in the Atlas and a roof with snow alone can grow.
- `POST /api/atlas/rebuild`: loads changed by hand take the list of forces with them, and shares of a mix (`strategy_weights`) replace the former ones.
- **The first body fits its own forces:** a design from an AI whose weakest part does not reach the required factor is made thicker there, and one that is many times too strong is made slimmer, never thinner than the grid can show. The change stays only when the same check of the finished body likes it more, and a note says what was done. Sizes of sections named in the request are left alone; a correction in words is never fitted.
- **What a pattern carries and what it gives the eye (Studio):** at the chosen pattern two short sentences, how it works in a beam and in a plate and what it does for the look, and where to use it. They come from measured samples (`static/atlas/data/patterns.json`); a smooth box and shape optimisation alone were stiffer than every pattern, and the program says so.
- **Glass in windows, only in the picture:** windows of a building get quiet panes in the Atlas, so that a closed hall looks closed. The body, its files and all calculations stay without glass, and the screen says so.
- A file of one's own is in millimetres unless chosen otherwise and shows its size before it is loaded (`POST /api/atlas/measure`, changes nothing). The command for a chat can be read before copying.
- The layer “Bed” shows the bed of the printer under a body that is not divided yet.
- **A `keep_out` that cuts away a fifth of a member or more is named** in the warnings: a railing could vanish in silence.

### Changed
- **The words for the AI:** a thing is whole and ready to use (a building has walls all round, a gate and windows, unless its name or the user says open), and one principle from nature runs through it at once. A roof, a tabletop and a seat stay closed. A simple, smooth form is made when the user wants one. A wall with openings of any shape (`wall`) is now described to the AI. In a blind trial of 24 bodies the character rose from 4.3 to 6.9 and the use from 7.1 to 8.4 of 10.
- A strong model has 15 minutes for a design instead of 8: a house of 100 members needs up to 11, and past the limit the user got a template.

### Fixed
- After the remarks of a person who saw the Atlas for the first time: the scale of colours no longer lies on the field for a change, a drawer no longer covers the start field and the language switch, each model is listed once, a long title is whole, numbers on the body of a phone have their meaning beside them, and the buttons of a phone fit.
- The command for a picture of an idea no longer names a made-up size (120 × 80 × 120 mm) and material: it quotes the sizes the user wrote.
- JSON without a body is no longer called “only text”; a body from a file is no longer called the body of an agent.
- The bar of the classic Studio fits a window of 1440 px.
- **“Holds” no longer comes from a check with fewer load cases than the project has.** A program or an agent may ask for one case only; the verdict is then “Undecided” and names what was left out.
- A page from the internet cannot change the program without `Origin` either: `Referer` and `Sec-Fetch-Site` are read too, also for the two GET addresses that change something. A `Host` like `[::1].example.com` is refused.
- The rounded edge of a designed window and a step in the outline of a wall are no longer reported as a hole that is not in the design.

## [v1.6.0] — internal, first published with 1.8.0

### Added
- **Joints that grow from the form** (bud, vine, calyx, suture), visible or hidden; every assembly step is checked; plates, 3MF and a guide in Polish and English.
- **A middle like in a bone** for printed parts: dense where the forces are, full at joints, necks and screws. Printing usually takes 30–55% longer.
- **Force paths:** a quick preview of how the forces run.
- **Design preferences** (daylight, water, cleaning, little material and others), nothing ticked by default.
- **The same strength check for your own STL / 3MF**, with progress and a stop button.
- Rounded plate corners (`corner_mm`), a switch for members added by the program (`added_branches`), floor friction and loads that act together (`load_cases[].zones`).
- `.biotop.zip` opens on another computer.
- **Forces on the “AI Decisions” card:** the AI proposes what presses on the thing, how much and why, in plain words (kg for weights). Every force can be switched off, changed or joined by your own; your numbers are kept exactly, assumptions are only a hint for the design. After the build the list says what was really computed. MorfoPilot gives the same list when asked “What forces?”.
- **Note about a push from the side:** when only downward forces were computed, the program says so and offers a push of 10% of the carried weight (a rule of thumb, you may change it). The click keeps the load cases computed so far, and the result includes tipping and sliding.
- **“Holds” never leaves out a load:** a load (zone, loaded plate, area load, snow, wind) that no computed load case has whole, and a force of the list without a place in the project, make the verdict “Undecided” with their name and size. One click adds the missing load cases; the present ones stay. Until now a project that listed only some zones in its load cases could pass without its books or snow.
- **“Holds” is about the size of the listed force, too:** when the list says 500 kg and 2 kg were computed, the verdict is “Undecided: 500 kg on the list, 2.04 kg computed”. The same when a listed force was computed in another direction, or a push “from any side” only from some sides. One click sets the force as on the list, another one corrects the list. A force that acts both ways (pushing and pulling) has to be computed both ways. Rounding (up to a tenth) does not stop the verdict, and neither does more than the list; the card then shows both numbers.
- **The wind blows from four sides:** until now only along `wind_dir_deg`, both ways, so a shelter could “hold” with the wind on its long side never computed. Now every wind case has its twin at a right angle (`wiatr w poprzek+` / `wiatr w poprzek-`).
- **“Holds” never leaves out an own weight that matters:** when it is switched off (`include_self_weight: false`, gravity of 0 g, or `self_weight: 0` in every load case) and is more than 5% of the computed forces, the verdict is “Undecided: the own weight (about 11.5 t) was not computed”, with a button that adds it. Below that a small remark says how much it weighs, also when the program itself leaves it out (under 2%); until now that happened in silence.
- An AI that forgets a loaded plate in the load cases, or a force of the list, is corrected before the build: the program adds the cases and asks once where the force acts. This also works in the loop of iterations.
- `loads.forces` in the project, `forces` in `/api/state` and in the MCP state, `value` and `skip` in `POST /api/notices/fix`, `loads_left_out` and `forces_left_out` in the check.

### Changed
- **“Holds” is stricter:** surface stress instead of the middle of an element, a reserve for the grid, and the full required factor at the weakest place, which is named together with how much to thicken it. Buckling, tipping over and sliding are checked for every body.
- The user, never the AI, decides whether the finished body is checked. A body without a check says so.
- The style comes from the words, corrections and chosen preferences only.
- Default gap of the new joints is 0.10 mm.

### Fixed
- **“Holds” no longer outlives a change:** after a change of the project without a new build, the screen, the MCP state and the package kept the result and the files of the body from before the change. Now the result goes away at once, the package leaves the old body out and 3MF builds a new one.
- Frayed roofs and seats: a hollow inside no longer breaks through thin parts.
- Threads under seats, cushions made of a load, bars coming out through a plate.
- The mass told when the inside is filled counts the members added by the program.
- An AI that is not connected no longer replaces the project with a template.
- About 270 texts that stayed in Polish on the English screen.
- **40 kg of books could become a tonne:** a weight of the user on a plate with its own `width_start` / `width_end` was spread over an area taken from the radii, so the pressure came out many times too large.
- Two load zones of the same name: load cases applied only the first one. Now both act.
- **Instructions for agents:** a push from any side is carried by four load cases (`carried_by: []`), the unit `kPa` is on the list, a `point` case has the force alone, a loaded plate needs no `load` zone, and one good form is enough outside the concept card. A plate ends half its thickness beyond its first and last point; the schema and the guides say so now (no shape changed).
- **Feet joined with a tie no longer get the advice to join them with a tie.** The check holds the feet, so the floor took the outward push of the legs and a tie near the floor got almost nothing; lowering it made the notice worse. When friction does not cover this push, the thing is now computed once more with feet that may slide. If it holds as well, the notice says that no screws are needed and why; if not, it says how much is lost and how far the feet move apart.
- **Sentences that contradicted themselves:** “the factor against tipping is 1.5, at least 1.5 is needed” (it was 1.494). A number below its limit is now written so that it reads as below it, also for sliding, buckling, wall thickness, deflection and loads that stay for months.
- `biotopo_check_progress` gives the notices together with the finished result.
- **Time and memory of the exact buckling** were announced as 6–18 min and 5.4 GB for a check that took 135 s: the program counted a grid it does not use and learned its speed from the wrong amount of work.
- **The line under the four views** showed the stress of the quick calculation (0.05 MPa) beside the verdict of the check (4.4 MPa), and no volume, mass or wall. All its numbers now come from the check of the verdict; without a check it says “estimate”. The words are in proper Polish, or in English (`lang=en` in `/api/preview_render` and `biotopo_render_preview`).
- A force of the list in kPa pressing down or from the side was read as newtons.
- Switching the language now also changes the tooltip of the origin of the design and the list of core materials; the chosen material stays.
- A load case with `reverse` whose `zones` do not name that load applied it twice; now it acts the opposite way once.
- Opening a project that failed half-way left its design under the name of the former project, and the next save overwrote that one. Now a save makes a new project.
- Snow or a load per area on a sheet thinner than the analysis grid was lost without a word, and the verdict could still be “Holds”. Now it is “Undecided” and says how much was computed.
- A 3MF file of your own could not be read on a fresh installation: a library was missing.
- **Linux:** when the first installation stopped because `python3-venv` was missing, the next one kept the half-made environment and blamed the internet connection. Now it starts again by itself.
- **Windows, important:** projects were saved inside the program folder instead of `Documents\BioTopStudio`, and uninstalling, or installing a newer version from the ZIP, deleted them although the program promised to keep them. Now they are saved in Documents; the first start copies the older ones there, and the uninstaller takes them out before it deletes anything.
- **Windows:** the first start after the installation no longer checks and installs all the libraries once more.

### Before you update
- **Safety factors of older projects will be lower:** 1.5.1 could overstate them. Check again anything that carries people or hangs above them.
- BioTop-Bench results of 1.5 and 1.6 are not comparable.
- Opening BioTop through your own domain without a key needs `BIOTOPO_ALLOWED_HOSTS=your.domain`.

## [v1.5.1] — 2026-12-23

### Added
- **Connect AI:** one starter prompt with the complete MCP configuration; pasting it into Antigravity, Claude Code or another agent is enough. The **AI Models** window shows Antigravity as connected only after an agent has really used BioTop, and has a button that opens the right dialog.
- **Scale button (✋)** shows or hides the hand / human / bolt silhouette. **Shape / stress** curtain replaces the old bounding-box comparison.
- **Windows:** the program runs as **BioTop Studio** in Task Manager; ending it stops the server, and a second click on the icon shows the running program.
- The release workflow installs, starts, closes, upgrades and uninstalls the Windows package before publishing it.

### Fixed
- **MCP server** started from another folder no longer fails with `No module named 'biotopo'`.
- **Close (⏻)** removes the 3D view and always ends the server within a few seconds, also during a calculation.
- Clipping to the bounding box is the same in both engines; cached stress results are not reused for a moved bounding box.
- Demolding direction in the audit of open-top moulds; mould ZIP download for open-top mode; no false "disconnected" warning for removable and modular moulds.
- Mould parts stay watertight after STL export (very short edges).
- Projects are saved atomically, so a crash or a full disk does not leave a truncated project.
- A warning when the requested voxel size has to be raised.
- The interface wraps correctly at 1366 px, in Polish and English.
- Public demo mode is off by default in Docker, and hides host paths in messages.

## [v1.5.0] — 2026-12-22

### Added & Improved
- **Fast check of the finished body:** new multigrid solver, chosen automatically for larger models (`final_check_solver`: `auto`, `mg`, `amg`, `direct`; `final_check_threads`).
- **Engine 2.0 (optional, `engine: "v2"`):** wider support for solid prints and lower memory use when v2 also computes the mesh.
- **BioTop-Bench:** results record the engine and solver, so rankings never mix them; several attempts per task.
- More English translations of the AI settings.

### Fixed
- The experimental concrete splitter is clearly marked as experimental, is off by default and reports wrong seams with a readable error.

## [v1.4.1] — 2026-12-20

### Removed
- **Smooth NURBS STEP export (`D16`)**: removed `biotopo/bridges/smooth_step_exporter.py` and `tests/test_d16_smooth_step.py`; standard faceted STEP export (`GET /api/download/step_body`) remains. Legacy `?step_mode=smooth_nurbs` requests do not error and return the faceted STEP with `X-Biotopo-Warning: smooth_nurbs removed in 1.4.1`.

### Fixed & Stabilized
- **Public demo compute queue (`P0.1`)**: added `/api/bench/evaluate` to `COMPUTE_QUEUE_PATHS` in `biotopo/web/public_sandbox.py` so concurrent benchmark evaluations are bounded by `BoundedSemaphore` and return `429` when full.
- **Dynamic `NOWOŚĆ` feature badges (`P0.2`)**: synced `BIOTOP_CURRENT_FEATURE_RELEASE` from `/api/health` (major.minor matching) and tagged D14 (`#chkPreviewGrid`) and D15 controls with `data-new-in="1.4.0"`.
- **NumPy `<2.6` pin (`P0.3`)**: pinned `numpy>=1.26,<2.6` in `pyproject.toml` and `requirements.txt` and added `tests/test_skimage_numpy_guard.py` to detect when upstream `scikit-image` fixes its NumPy 2.5 `DeprecationWarning`.
- **Release clean-tree guards (`P0.4`)**: added `git diff --quiet && git diff --cached --quiet` checks to `.github/workflows/release.yml` and `scripts/sync_public_release.sh`.
- **Structured warning logs (`P1.5`)**: replaced silent `except Exception:` blocks in `iterative_agent.py`, `formwork.py`, `freecad_bridge.py`, and `bionic_sdf.py` with `logger.warning(..., exc_info=True)` (and `FreeCAD.Console.PrintWarning` inside generated FreeCAD scripts).
- **`final_check.py` `RuntimeWarning` (`P2.9`)**: moved barycentric `zhit` interpolation inside the existing `np.errstate(divide="ignore", invalid="ignore")` block.
- **Test & state isolation**: cleared global `PIPELINE_CANCEL_EVENT` on start and in `finally` of standalone `_run_stage2_fem` (plus an `autouse` pytest fixture in `tests/conftest.py`); made `biotopo/print3d/profiles.py` respect `BIOTOPO_WORKSPACE_DIR` so local `workspace/printer_profiles.json` calibrations do not leak into tests; switched 7 raw `fetch('/api/` calls in `studio_app.js` to `apiFetch`; updated outdated assertions in `test_d10_coated_skeleton.py` and `spy_eval` (`**kwargs`) in `test_web_ai_audit_fixes.py`.

### Known Issues (tracked for v1.4.2)
- `test_48_stroke_hollow_car_stage3_watertight_and_fast` (pre-existing on `v1.4.0`): synthetic 48-stroke hollow shell car detaches a small second component (2 connected components instead of 1); marked `xfail` without weakening assertions.

## [v1.4.0] — 2026-12-20

### Added & Improved
- **D15 — Orthotropic FDM FEM (Tsai-Wu), Linear Buckling $K_G$ & Goodman Fatigue:**
  - Opt-in 6×6 orthotropic stiffness tensor (`build_orthotropic_D_matrix`), load-linear Tsai-Wu criterion (`sf_tsai_wu = 1/FI >= target`, replacing von Mises in `meets_target` when enabled), linear eigenvalue buckling (`solve_linear_buckling`, Euler-validated < 5%, targets `3.0` thin-walled / `2.0` solid), and Goodman fatigue (`compute_goodman_safety_factor` with composite core masking).
  - Exposed public `voxelize_mesh` alias in `final_check.py`, added optional `Material.ez_ratio` / `Material.fdm_strengths_mpa`, hardened `f_star` / `fdm_strengths_mpa` / `bool` parsing edge cases, and wired REST (`/api/final_check`), MCP (`biotopo_final_check`), and Studio UI controls.
- **D16 — Smooth B-Rep NURBS STEP Export (Opt-In Beta):**
  - Added `biotopo/bridges/smooth_step_exporter.py` with analytic plane/cylinder detection, B-spline surface fitting via FreeCAD/OpenCascade, volume-delta verification (`|ΔV| <= 4%`), and automatic fallback to faceted STEP (`X-Biotopo-Step-Mode` / `X-Biotopo-Warning`).
  - Wired to `GET /api/download/step_body?step_mode=smooth_nurbs`, MCP `biotopo_export_cad`, and Studio UI (keeping `faceted` as default).
- **D14 — Engineering Measurement Grid & Zone Annotations (`Vision Critic Boost`):**
  - Added opt-in `annotate_engineering_grid` on 4-view sheets (`< 300 ms` CPU) with adaptive mm pitch, `A/L/K` zone labels, force arrows, and `HS1..HS3` von Mises hotspots.
  - Enabled by default for multimodal Vision Critic (`iterative_agent.py`) and MCP `biotopo_render_preview`, with an opt-in checkbox (`#chkPreviewGrid`) in Studio UI.
- **D13 — `BioTop-Bench` (25-Task 3D Physics Benchmark for AI Agents):**
  - Deterministic 25-task catalog across 5 categories (`BM`, `BI`, `TC`, `DF`, `BA`), `evaluate_benchmark_submission` / `run_benchmark_suite`, hidden-split seed generator + `validate_seed` / `select_valid_seeds`, and `pass@1` multi-seed interval leaderboard (`biotop-bench-leaderboard/3`).
  - Wired REST `/api/bench/*` and MCP `biotopo_bench_*` tools (bringing MCP 2.0 to **25 annotated tools**), and recalibrated `BA-01` / `BA-02` natively onto `bionic_architecture` (`ENGINE_LIMITED_ARCHETYPES = ()`).
  - Added Phase 4 signing & reproducible harness preparation: `HMAC-SHA256` score signing & provenance stamping (`biotopo/benchmarks/signing.py`, `catalog_sha256`, `engine_version`, opt-in `require_signature` / `require_same_provenance` in `leaderboard.py` & `/api/bench/*`) and `scripts/run_bench_harness.py` (`run`, `select-seeds`, `diag-standard`, `verify`).
- **D17 — Engine 2.0 R&D Prototype (`Sparse Block Grid 8×8×8` SDF & `Matrix-Free` Hex8 PCG):**
  - Isolated opt-in modules `sparse_block_sdf.py` (81–94% RAM reduction on 128³–384³ spheres/brackets) and `matrix_free_fem.py` (element-by-element Hex8 operator matching `FEMProblem` to `~1e-12`).
- **SDF & Architecture Reliability Fixes:**
  - Enforced strict SDF-level `bbox → keep_out → pads` ordering before marching cubes.
  - Passed `allow_degenerate=False` to `marching_cubes` across `bionic_sdf.py`, `bionic_advanced.py`, and `formwork.py` (fixing non-watertight meshes on `BI-04 standard` and `TC-01 high`).
  - Fixed `bionic_architecture` structural/keep-out zone routing (`use_arch_shell`, stopping `keep_out` coercion into `room_cavity`) and accurate `bbox_exceeded` bounds checking against `[-b/2, +b/2]`.

## [v1.3.1] — 2026-12-19

### Added & Improved
- **S1 — Quick Wins & Integration Polish:**
  - Live `fetchState` coalescing wired to SSE version stream; hoisted `syncQuickProviderSelect` / `refreshAiProvidersUI`.
  - True `Twórca ↔ Inżynier Lab` density separation via `.wow-engineer-only` classes on advanced controls.
  - Wired `D8`/`D9` `assembly_manifest` (`keystone`, `insertion_vector`, `assembly_step`, tendon paths) into `#wowAssemblySlider` and `loadSplitParts`.
  - Wired `D12` narrow-band / `wgpu` capsule SDF acceleration into `bionic_sdf.py` (`sdf_accel_backend` telemetry).
  - Opt-in `final_body` verification (`run_final_check`) inside `iterative_agent.py` with `load_path_ok` critic penalty.
- **S2 — Safe Public VPS Sandbox (`BIOTOP_PUBLIC_DEMO=1`):**
  - Added `biotopo/web/public_sandbox.py`: `DemoSessionRegistry` (`workspace/sessions/<uuid>/` with 2 h TTL cleanup), `BoundedSemaphore(2)` compute queue (`429`), ephemeral BYOK header context (`X-BYOK-API-Key`, `X-BYOK-Provider`), and path redaction (`sanitize_public_payload`).
  - Blocked dangerous host endpoints (`/api/server/shutdown`, `POST /api/ai/settings`, `/api/open_freecad`, `/api/open_blender`, `/api/antigravity/launch`) with `403 Forbidden` in public demo mode, plus security headers (`nosniff`, `SAMEORIGIN`, `Referrer-Policy`).
  - Hardened non-root `Dockerfile` (`USER 10001:10001`), `docker-compose.yml` (`no-new-privileges`, `mem_limit`, optional `public-vps` Caddy profile), and `deploy/Caddyfile` (`max_size 25MB`, HSTS, edge blocks).
- **S3 — CAD-Grade Viewport 3D & AI Command Deck:**
  - Unified assistant providers (`antigravity_mcp`, `gemini_cli`) across `app.py` and `param_assistant.py`.
  - Added `POST /api/ai/test_connection`, `#aiConnectionTestResult`, and auto-updating Vision warning banner (`#aiVisionWarnBanner`).
  - Added *Pause & Steer* and *Best-So-Far* loop controls (`pause_check`, `steer_consumer` in `iterative_agent.py`; `/pause`, `/resume`, `/steer`, `/restore_best` endpoints and `#aiJobPanel` UI).
  - Upgraded `Click-on-Mesh` with world-space normal orientation and hover ghost preview; upgraded `morpho_lab.js` gizmos with axis lock (`X/Y/Z`), snap (`Shift`=5 mm, `Alt`=1 mm), and live `Δx, Δy, Δz` HUD.
  - Added 2D Reference Annotation Sketchpad (`openRefAnnotatorModal`), `toggleTensegrityDualPreview`, and dedicated `.ag-toast-err` styling.
- **S4 — MCP 2.0 & Interactive 3D MCP App:**
  - Upgraded `biotopo/mcp_server.py` with `ToolAnnotations` on all 22 tools, 7 `@mcp.resource` primitives (`biotopo://state|metrics|spec|materials|presets|stl` + `ui://biotopo/viewer.html`), 3 `@mcp.prompt` templates (`zero_bias_architect`, `dfam_critic`, `keystone_bridge`), Streamable HTTP transport (`/mcp`), `/health` route, and optional Bearer auth (`BIOTOPO_MCP_TOKEN`).
  - Added self-contained offline WebGL 3D Viewer MCP App (`biotopo/mcp_apps/viewer.html`) with binary/ASCII STL parsing, Solid / RTG Fresnel / Wireframe modes, interactive CT Scan clipping plane (`X/Y/Z` + Auto-Scan), Wolff stress trajectory & hotspot overlay, and app-only `biotopo_viewer_get_mesh` (`visibility: ["app"]`).
  - Added registry/plugin manifests under `integrations/mcp/` (`server.json`, `smithery.yaml`, `README.md`) and `integrations/antigravity/` (`plugin.json`, `mcp_config.json`), and updated `/llms.txt`.

## [v1.3.0] — 2026-12-19

### Added & Improved
- **Portable GPU / iGPU / CPU / VPS Acceleration (`compute_backend.py`, `D12`):**
  - Cross-platform compute profile (`GET /api/system/compute`, `compute` in `/api/health`) classifying discrete GPU, integrated iGPU, and CPU-only VPS hosts with zero hard GPU dependencies.
  - Public VPS safety caps via `BIOTOP_PUBLIC_MODE=1` (`BIOTOP_MAX_WORKERS`, `BIOTOP_MAX_VOXELS`, `BIOTOP_MAX_COATING_CELLS`) and `BIOTOP_COMPUTE_DEVICE=auto|cpu|gpu`.
  - Optional `pyproject.toml` extras: `gpu` (`wgpu`), `cpu-jit` (`numba`), `accel` (`wgpu` + `numba`).
  - Two-level Narrow-Band SDF + Numba parallel CPU fallback (`biotopo/engine/narrow_band_sdf.py`) and portable WGSL/Vulkan compute kernels (`biotopo/engine/gpu_kernels_wgpu.py`) for capsule SDF and `spray_skin` visibility sphere-tracing (RTX 3060 / AMD / Intel iGPU / Apple Silicon).
- **R&D Engine Series (`D7–D10`) Merged & Wired:**
  - **D7 (Turbo-Engine):** vectorized Wolff stress upsampling, AABB streamline slicing, fast NumPy Z-buffer preview rendering, opt-in GA parallelism (`BIOTOP_GA_WORKERS`), and `compute_organic_growth_phase` (`GET /api/morpho/growth_phase`).
  - **D8 (Splitter 2.0):** 5 self-locking interlocking joinery families (`voussoir_wedge`, `osteomorphic_tia`, `condyle_tendon`, `tapered_dovetail`, `branch_bayonet`), `split_trigger` (`bed_overflow` / `intentional_modular`), `joinery_target` (`direct_print` / `segmented_formwork`), `assembly_manifest.json` telemetry, and `mu_static` in `materials.py`.
  - **D9 (Modular Mold):** dedicated `FormworkSettings.mode = "modular_mold"` with undercut-free sectors, core plugs, self-locking keystone collar, tongue-and-groove seals, `GET /api/download/modular_mold_zip`, and `demolding_sequence.json`.
  - **D10 (Coated-Skeleton Fab):** `COATING_MATERIALS` / `COATING_BATHS`, `CoatingSettings`, `FunctionalZone.role = "membrane"`, `POST /api/coating/audit` & `/api/coating/apply`, composite coating FEM (`coating` + `export_deformation_field` in `final_check`), MCP tool `biotopo_coating_audit`, and Studio UI panel (`#coatingFabCard`) with 3-state `ok` (`True` / `False` / `None` unassessed) and `WINDOWS_OFF_AXIS` warning handling.
- **D11 — Multi-Material & FGM `.3mf` Export (`biotopo/print3d/export_3mf.py`):**
  - `GET /api/download/3mf` generates slicer-ready `.3mf` packages for Bambu Studio / OrcaSlicer / PrusaSlicer with FGM infill modifiers (`100%` / `60%`) derived from `.biotop.field.npz` and load/anchor zones, plus optional multi-extruder parts.
- **Tor A1 — Closed `Reality Bridge` Loop & FEM Cache/Warm-Start:**
  - All 5 `reality_calibration` coefficients (`calibrated_wall_offset_mm`, `calibrated_seam_clearance_mm`, `xy_shrinkage_comp_pct`, `measured_strength_factor`, `overhang_limit_deg`) wired strictly in `print_3d` mode across `materials.py`, `bionic_sdf.py`, `analyzer.py`, and Stage 4 splitting.
  - Fixed `_fem_cache_key` (removed cosmetic `bionic_flair`/`trabecular_scale_mm`; added `mesh_quality`, `internal_core_mode`, `design_scope`, `cal_strength`) and added `xphys` warm-start.
- **Tor A2 & WOW Wave 1/2 UI:**
  - Automatic per-release `✨ NOWOŚĆ` / `✨ NEW` badge system (`BIOTOP_CURRENT_FEATURE_RELEASE = '1.3.0'`, `syncNewFeatureBadges`).
  - SSE stream `GET /api/events` with graceful polling fallback and true server-side `cancel_event` inside `TopologyOptimizer.run()`.
  - Editable `#zonesList` with inline editing and 3D *Click-on-Mesh* raycasting, architectural statics creators & geometry audit card (`#archCreatorsCard`), and custom cut-plane inputs in Stage 4.
  - Dual-world visual identity, Fresnel RTG shader, Stencil Cap CT Scan, Before/After curtain, scale silhouette, `Twórca ↔ Lab` toggle, D10 scalar maps (`coating_thickness`/`spray_visibility`/`r_min`), Breathing Deformation (`u_static_mm`/`mode1_disp_norm`), Living Morphogenesis playback, D8/D9 exploded assembly slider, and `.webm` Story Reel recorder.

## [v1.2.0] — 2026-12-15

### Added & Improved
- **Engineering Final-Body FEM (`final_check`), Real Scale & Environmental Loads:**
  - Real-scale object FEM when `model_scale > 1` (`real_scale`), permanent gravity self-weight (`LoadCase.self_weight`), and full-scale modal mass/frequency calculation (`load_mass_factor`).
  - Selective sliding-bearing support constraints (`FunctionalZone.fixed_dofs`, e.g. `'z'`, `'yz'`, `'xz'`) in static, thermal, and modal FEM, with rigid-body-motion detection and support-conditioning diagnostics (`support_dofs`, `support_warning`).
  - Snow (`loads.snow_kpa`) and windward/leeward shadowed wind (`loads.wind_kpa`, `loads.wind_dir_deg`, `wind+`/`wind-` cases, `LoadCase.wind_factor`) surface loads in real object scale (`climate_loads`).
  - Short-, dynamic-, and long-term elastic moduli (`e_mode = "short" | "dyn" | "long"`, `Material.E_dyn_mpa`, `Material.E_long_mpa`) across concrete, 3DCP, geopolymer, and GL24h timber materials.
  - Thermal pre-strain (`temperature_uniform_k`, `alpha_per_k`) and multi-load-case governing envelope (`load_cases`) wired through REST API (`/api/final_check`), MCP (`biotopo_final_check`), and Studio UI.
- **Architectural Statics Creators, Primitives & Geometry Audit:**
  - Dedicated parametric creators: arch/bridge statics (`arch_statics`), funicular shell form-finding (`shell_formfinding`), and 3D force-equilibrium arboreal supports (`tree_statics`).
  - Standalone curved `shell` and `wall` stroke primitives, exact `flat_top` passing-trunk preservation, exact `polygon` `keep_out` CAD booleans, targeted `cutout` `applies_to`, and BESO plate stress-map fenestrations (`GET/POST /api/plate_stress_map`).
  - Independent geometry continuity & merged-stroke contact audit (`geometry_audit.py` / `POST /api/audit/geometry`) and non-overwriting project save defaults (`overwrite=False`).
- **Composite Skin+Core FEM & Mass:**
  - Voigt-bounded Hashin-Shtrikman effective modulus for composite cores.
  - True two-material Hex8 voxel FEM in `final_check` (distinguishing outer skin from enclosed cavity pockets, with pure-skin fallback for `monolithic_solid` or zero-cavity geometry).
  - Accurate combined `skin + cavity` composite mass calculation in `analyzer.py`; non-foam cores are no longer coerced into `structural_foam`.
- **Formwork & Materials:**
  - Single-piece open-top casting mold mode (`FormworkSettings.mode = "open_top"`).
  - Demolding undercut area and angle audit report, plus air vents placed across all local ceiling peaks.
  - Rheology-aware automatic widening of pour and vent ports (`auto_adjust_ports_for_flow`).
  - Added structural casting `gypsum` material and updated `concrete.min_feature_mm` to `15.0 mm`.
- **Architectural, Scale-Model & Print Prep:**
  - Scale-model mode (`scale_model_mode`) with automatic nozzle-safe thickening and a 1:1 full-scale dimensions report.
  - Exact flat-top `plate` roofs (`flat_top`) free of capsule waviness and rib blend bulge, plus distributed `surface_pressure_kpa`, `add_solid_boss=False`, and `clip_to_bounding_box`.
  - Top-down plate Von Mises stress map (`GET/POST /api/plate_stress_map`) and stress-driven skylight fenestrations (`fenestration_max_area_pct`, `fenestration_stress_threshold_mpa`).
  - Sampled curve/node export (`GET /api/download/skeleton_json`) and `1920×1080+` transparent single-view preview renders (`POST /api/preview_render`).
  - 3D force-equilibrium arboreal support generator (`tree_statics` / `POST /api/architectural/tree_support`).
  - Multi-criteria print orientation scoring (stability/tipping risk, bed contact area, `-Z` roof-down preference, and support mark placement) plus user-defined cut planes (`custom_cut_axis`, `custom_cut_offset_mm`, `custom_cut_points`) and `auto_lay_flat` with dowel pins.
- **Solver, Optimizer & Diagnostics:**
  - Tight active domain bounds for `plate` and `box` elements and validator warning for thin curves (`< 1.5×` voxel size).
  - User-respected `smoothing_iterations` with thin-curve Taubin compensation and `stroke_radius_audit`, removal of the 2.8% floor on `organic_blend_radius`, exact `preserve_exact_thickness` for `solid_body` zones, and exact `flat_base_cut` with offset reporting.
  - Mirror symmetry filtering (`optimizer.symmetry`), design vs. total achieved `volume_fraction` readout, `stress_constraint_active` flag, reliability warning for thin members (`< 3` FEM elements), and accurate `self_weight_mass_kg` computed from high-resolution SDF volume.
- **AI Director, Web API, UI & Release Tooling:**
  - `compute_spec_diff` structural diffs for `strokes` and `zones`, removal of unrequested `strategy_weights` injection, and full flat & nested `manual_overrides` support with `strict=true` (HTTP 422) in `POST /api/ai/refine_model`.
  - `POST /api/preview_render` JSON body support with unknown-key `warnings`.
  - English localization for the left panel and activity log, `412px` mobile layout/overflow fix, wall perimeters readout fix (`manufacturingCtrl.getWallPerimeters()`), FreeCAD availability indicator in the STEP export menu, dead `#assist*` JS/CSS cleanup, gypsum & GL24h PBR render profiles, and safe boundary-anchored version bump & release tag automation.

## [v1.1.1] — 2026-12-12

### UI & Workflow
- Studio UI cleanup (index.html, CSS, studio_app.js), reworked Prompt Director, manufacturing panel additions, expanded formwork materials, and composite FEM / bionic SDF fixes.

### Removed
- Removed the legacy `#assistCard` Parameter Assistant UI card and `NOWOŚĆ` badges from the Studio UI (consolidated into **MorfoPilot AI** / Prompt Director; the `/api/ai/assistant/*` API endpoints remain available).

## [v1.1.0] — 2026-12-10

### Engineering Verification & CAD Export
- **Final-Body Voxel Hex8 FEM Verification:** Added post-generation voxel Hex8 FEM check (`POST /api/final_check`, CLI `final-check`, MCP `biotopo_final_check`) with UI button, auto-check toggle, multi-load-case single factorization, and automatic voxel coarsening for large parts.
- **Whole-Body Faceted STEP Export:** Added `/api/download/step_body` for exporting the complete finished solid body alongside interface-only STEP zones.

### AI Reliability & Import Upgrades
- **Model-Aware Timeouts & Honest Fallback:** Per-model/effort AI timeout floors, explicit `ai_fallback` flag with red UI banner, tolerant chat-JSON import, and improved offline parameter synthesis.

### Installers, Packaging & Public Releases
- **Windows Installer Reliability Fixes:** Fixed PowerShell 5.1 `Buffer.BlockCopy` crash in `Get-DepsHash` (`MemoryStream` rewrite), added `ensurepip` fallback, unbuffered real-time `pip` progress streaming, `UseMnemonic = $false`, `installer.log`, and safe GUI exception handling.
- **Terminal Installer Option (`install_windows_cli.bat`):** Added a dedicated terminal-mode launcher alongside `install_windows.bat` (GUI).
- **Clearer GitHub Releases & Download UX:** Top-level OS download/install matrix in `README.md` / `README_PL.md` and release notes template in `.github/workflows/release.yml`.

## [v1.0.0] — Initial Public Release

### Breakthrough Morphogenesis & Physics Engine
- **Dual Conceptual / 3D Print Mode (`design_scope` & `print_structure_mode`):**
  - Clean separation between **Zero-Bias Conceptual Mode** (`design_scope = "conceptual"`, unrestricted physics without printer bed/nozzle clamping) and **DfAM 3D Print / Formwork Mode** (`design_scope = "print_3d"`).
  - Five manufacturing strategies: `auto`, `solid_slicer`, `bionic_infill`, `hollow_shell`, and `formwork_fill`.
- **9 Internal Core Architectures (`internal_core_mode`) & Project Soul:**
  - Dedicated interior synthesis across 9 bio-inspired structures (`trabecular_bone`, `tpms_minimal`, `cellular_spinodoid`, `avian_pneumatic`, `hollow_shell`, `micro_truss`, `fgm_field`, `fractal_vascular`, `monolithic_solid`), paired with **Core Efficiency (Bone Index)**, **Technology Gap** notices, **🦴 X-Ray (RTG)**, and animated **🔬 CT Scan** interior inspection.
- **Hex8 FEM + Asymmetric Tension/Compression & Buckling/Modal Awareness:**
  - Stress-constrained 3D Hex8 topology optimization with asymmetric compressive strength ratio, first eigenfrequency (`first_eigenfreq_hz`), and buckling load factor estimation.
- **SGLD + Memetic Genetic Algorithm / Pareto / MAP-Elites:**
  - Exploratory perturbation mechanisms (**SGLD** with **Cosine Annealing**, **Spatial Dropout**, and reproducible **Seed**) to escape local minima.
  - Evolutionary **Memetic GA** search (`run_genetic_topology_evolution`, `breed_variants`) producing non-obvious Pareto-optimal topologies and **MAP-Elites** behavioral diversity archives.
- **Murray's Law Vascular Channels (`build_murray_vascular_sdf`):**
  - Hierarchical branching fluid/structural vascular channels synthesized directly inside the SDF field according to Murray's branching law.

### 3D Visualization, Telemetry & Showcase Studio
- **Wolff 3D Principal Stress Streamlines (`trace_wolff_streamlines`):**
  - Real-time 3D tension (amber) and compression (cyan) principal stress lines with animated flow pulses in the WebGL viewport (`morpho_lab.js`) and JSON export (`biotop_wolff_paths.json`).
- **Morphogenesis Growth Timeline & Volumetric Field Export:**
  - Frame-by-frame optimization timeline (`growth_frames` / `serialize_growth_frames_json`) plus `.biotop.field.npz` volumetric tensor field export (`xphys_3d`, `vm_3d`, `principal_dirs_3d`, `principal_sigmas_3d`).
- **Bioluminescent Studio UI, Cinema Showcase Mode & 1-Click WebM Recorder:**
  - 3-point ACES Filmic studio lighting, HUD overlay (`Tryb Kino`), and automated 360° turntable recording (`biotop_showcase.webm`) directly in the browser.
- **Lightweight 3D Render Studio (`render_studio.js`):**
  - Procedural Z-up Studio IBL (`PMREMGenerator`), `PCFSoftShadowMap` real-time soft shadows on a scale-adaptive shadow-catcher ground plane, 15 material-aware `MeshPhysicalMaterial` PBR profiles, 4 curated lighting presets (`BioLab`, `Studio`, `Clay`, `Dramatic`), smooth camera transitions, and 1-click **Studio PNG** snapshot export.

### Formwork, DfAM & Reality Bridge
- **Formwork & Casting Engine (`formwork.py` & `formwork_materials.py`):**
  - Lost formwork, tear-away V-groove shells, and 2-part ZIP casting molds with pour spouts and air vents.
  - Database of **14 pouring/casting materials** (PU foams, 2K resins, UHPC/concrete, gypsum, silicone), **9 fiber/rebar reinforcements**, hydrostatic pour pressure & exotherm calculator, and Organ-Fabrication bundle export (`organ_recipe_zip`).
- **Reality Bridge & Bionic Splitter:**
  - Physical 3-in-1 calibration coupon generator (`65×28×8 mm` STL) and empirical anisotropic shrinkage/clearance compensation (`reality_bridge.py`).
  - Voxel 3D EDT wall-thickness audit, automatic bed rotation, and Stress-Guided Cut splitting with alignment pins.

### External Interfaces, AI & Licensing
- **API, SDK, CLI & MCP:** FastAPI REST/OpenAPI (`/docs`, `/redoc`), Python SDK (`BiotopoClient`), remote CLI (`biotop_cli.sh`), MCP server (`biotopo-studio`), OpenClaw bidirectional `biotopo.ai_exchange.v1` integration, and FreeCAD / Blender bridges.
- **Cross-Platform 1-Step Launcher & Auto Hardware Profile:** Unified local offline bootstrapper (`start.py`, `start_windows.bat`, `start_mac_linux.sh`, Docker Compose) with automatic `auto` RAM/CPU hardware profile detection and bilingual `PL | EN` Web UI.
- **Dual-License:** Free for noncommercial/academic/educational/hobbyist use under **PolyForm Noncommercial License 1.0.0**; commercial use requires a separate written license via `QuantumIdea.pl` / `QuantumIdea.tech`.
