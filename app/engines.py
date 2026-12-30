"""What a finished model can be exported to (package3d.py makes them). By itself, so the server needn't load the 3D packages."""
# engine: (name, what is in it)
ENGINES = {"glb": ("glTF (.glb)", "The model as it is: one file, for the web, Blender and most tools"),
           "fbx": ("FBX", "One .fbx with its textures, for Maya, 3ds Max, Blender and others"),
           "unity": ("Unity", ".fbx with an LOD group, collision, and packed maps for URP and HDRP"),
           "unreal": ("Unreal", ".fbx with collision, LOD files, DirectX normals and an ORM map"),
           "godot": ("Godot", "One .glb with collision that Godot sets up by itself"),
           "stl": ("STL", "For 3D printing and CAD: the shape only, no colours, 100 mm at its longest")}
