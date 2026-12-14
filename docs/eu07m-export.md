# EU07M export (`.ng3d`)

File > Export > **[EU07] EU07M Model (.ng3d)** writes the scene as an EU07M model, the binary format the simulator loads
with `modelformat ng3d` in `eu07.ini` (`docs/eu07m-format.md` of the simulator). Unlike T3D, it carries **skinned meshes**
(armatures) and **animation clips** (actions), so a model made in Blender, or brought in from any format Blender imports
(FBX, DAE, glTF, BVH...), reaches the simulator with its animations.

## The same model as the T3D export

The export builds the submodels exactly as the T3D export does, with the included files written into the one model
(their parameters substituted), and makes of them what the simulator makes of that T3D when it loads it:

- the names (and the `_part<n>` parts of a mesh of several materials), the materials, the replaceable skins `-1`..`-4`, the
  colours, the `SelfIllum`, the distances, the `Anim` and the light points (`FreeSpotLight`) are those of the T3D;
- the axes are turned as the simulator turns a T3D at its load (`TSubModel::InitialRotate`: x the other way, y and z
  swapped, applied at the top of the tree: into the matrix of an animated submodel or one with a transform, else into the
  vertices of the submodel and on to its children);
- the children of a submodel are in the order the simulator puts them (the last one read first).

So the `.mmd` of a vehicle and the events of a scenery work on the `.ng3d` of the same model as on its `.e3d` / `.t3d`.
`eu07 -eu07m convert model.t3d model.ng3d` gives the same nodes and transforms for the parts the T3D can hold.

A vehicle whose `.mmd` animates a part at the top of the model that has no transform and no `Anim` in Blender gets that
part turned differently than the game does (the game marks it animated before it turns the model): give such a part an
`Anim` (anything but `false`) in its T3D properties.

## Armatures and skinning

- An armature becomes a node (as in T3D, a helper without geometry), and each of its bones a node under it, named as the
  bone, in its **rest pose**.
- A mesh deformed by an Armature modifier of an exported armature is **skinned**: its vertices go in the bind pose (the
  rest pose of the armature), each with its four strongest weights of the deform bones, normalised. A vertex without a
  weight follows the armature itself.
- An object parented to a bone hangs on the node of that bone, so it follows it.

## Animation clips

Each action of the exported objects (the active one or one in their NLA tracks) becomes a clip named **as the action**:

- the action is played alone (the other objects stay as they are in the scene) and sampled frame by frame over its frame
  range, so constraints, drivers and IK go in baked; the keys a linear interpolation doesn't need are left out;
- rotations are linear (the format has no cubic rotation); an action whose keys are all Constant becomes a step clip with
  its keys only;
- the clip loops when the action is Cyclic (Manual Frame Range) or its F-curves have a Cycles modifier;
- the clip plays on its own from the start of the scenario when the action has the custom property `eu07_autoplay` set
  to 1;
- the nodes the clips move keep the transform they have in the scene when no clip plays (the bones their rest pose).

Pantographs: the simulator can drive a pantograph of a vehicle by a clip named in its `.mmd`; the clip runs linearly from
folded at time 0 (`MinH` of the `.fiz`) to raised at its end (`MaxH`). Make one action going from folded to raised and
name the clip by the name of the action.

## Checking a file

`eu07 -eu07m validate model.ng3d` checks a file (its hash included) and `eu07 -eu07m dump model.ng3d` lists its nodes,
components and clips.

The writer itself is `eu07_tools/eu07m` (pure Python, no Blender): `ModelBuilder` takes the submodels, skins and clips,
`write()` makes the file, `read()` and `validate()` read and check one. Its tests: `python eu07_tools/tests/test_eu07m.py`.
Nothing is compressed (zstd and the codec of meshoptimizer are optional in the format).
