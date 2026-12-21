"""Make two small textured test models for the repaint-area brush (run with Blender):

  blender -b -P scripts/make-test-models.py -- <out folder>

  test_cube.glb  Blender's default cube, 2 m, sharp edges, one UV square per face (default unwrap)
  test_egg.glb   a UV sphere stretched into an egg, smooth, for rounded surfaces
Both get a checker texture so a repaint (or a preview tint) is easy to see.
"""
import bpy, bmesh, os, sys
out = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else "."
os.makedirs(out, exist_ok=True)

def checker(name):
    img = bpy.data.images.new(name, 512, 512)
    px = []
    for y in range(512):
        for x in range(512):
            c = 0.85 if ((x // 32) + (y // 32)) % 2 else 0.35
            px += [c, c, c, 1.0]
    img.pixels = px
    img.file_format = "PNG"; img.pack()
    return img

def material(img):
    m = bpy.data.materials.new("checker"); m.use_nodes = True
    t = m.node_tree.nodes.new("ShaderNodeTexImage"); t.image = img
    m.node_tree.links.new(t.outputs["Color"], m.node_tree.nodes["Principled BSDF"].inputs["Base Color"])
    return m

def export(obj, path):
    bpy.ops.object.select_all(action="DESELECT"); obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.export_scene.gltf(filepath=path, use_selection=True, export_format="GLB")
    print("wrote", path)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.mesh.primitive_cube_add(size=2)
cube = bpy.context.active_object; cube.name = "test_cube"
cube.data.materials.append(material(checker("cube_tex")))
export(cube, os.path.join(out, "test_cube.glb"))

bpy.ops.object.delete()
bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1)
egg = bpy.context.active_object; egg.name = "test_egg"
for v in egg.data.vertices:                  # narrower at the top: an egg, roughly
    z = v.co.z
    v.co.x *= 0.75 * (1 - 0.18 * z); v.co.y *= 0.75 * (1 - 0.18 * z); v.co.z *= 1.0
bpy.ops.object.shade_smooth()
egg.data.materials.append(material(checker("egg_tex")))
export(egg, os.path.join(out, "test_egg.glb"))
