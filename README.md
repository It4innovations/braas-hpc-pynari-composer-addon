# BRaaS-HPC-PYNARI Composer

A Blender add-on for composing and rendering 3D scenes with PYNARI (Python ANARI) in a visual node editor, locally or on HPC clusters through BRaaS-HPC.

## Overview

BRaaS-HPC-PYNARI Composer is a node editor in Blender that builds PYNARI rendering scenes. PYNARI is the Python binding of ANARI (ANalytic Rendering Interface), a standard API for scientific visualization renderers such as Barney, VisRTX and Helide.

You build the scene from nodes. The add-on turns the node tree into a stand-alone Python script. The script runs outside Blender, on your workstation or on a cluster. Blender itself does not need pynari or VTK.

With this add-on you can:
- **Compose scenes visually**: cameras, geometries, materials, lights, volumes and samplers as nodes
- **Generate a readable Python script** from the node tree
- **Render with any ANARI device**, for example `barney`, `barney_cpu`, `visrtx` or `helide`
- **Read scientific data**: VTK/PyVista, CZI, TIFF, SimpleITK, RAW, OpenVDB, NanoVDB
- **Build VTK pipelines** (filters, readers, sources) in their own node editor
- **Render on HPC clusters** with BRaaS-HPC, also interactively in the Blender viewport
- **Split large data over several MPI ranks** (data-parallel rendering with Barney)
- **Install pynari with Barney on the cluster** from Blender (JUPITER, Polaris, LUMI-G, Aurora; more clusters will follow)
- **Install the Python modules of the script on the cluster** from Blender
- **Let an LLM client build and edit the node tree** through a local MCP server

## Requirements

- **Blender 5.2 or newer** (tested with Blender 5.2.5 LTS and 5.3.0)
- No extra Python packages inside Blender.
- On the machine that runs the generated script:
  - Python with `pynari`, `numpy` and an ANARI device (for example Barney). On JUPITER, Polaris, LUMI-G and Aurora the add-on can install them (see [Installing pynari on the Cluster](#installing-pynari-on-the-cluster)).
  - Depending on the nodes used: `vtk`, `pyvista`, `Pillow`, `czifile`, `scikit-image`, `SimpleITK` or `openvdb`. The **Python Modules** panel lists them for your tree and can install them on the cluster (see [Python Modules on the Cluster](#python-modules-on-the-cluster)).
- Optional add-ons for cluster work:
  - **BRaaS-HPC**: the SSH connection and the cluster presets. Needed for remote file paths, the **Remote** panel, **Install Python Modules** and the MCP tool `inspect_remote_file`.
  - **BRaaS-HPC-Interactive**: runs the script of the **BRAAS HPC Output** node on a compute node (as a PYNARI interactive command).
  - **BRaaS-HPC RenderEngine**: shows the image of that script in the 3D viewport. Its port is used by the **BRAAS HPC Output** node.

## Installation

1. Download `braas-hpc-pynari-composer-v5.2.0.zip`.
2. In Blender, open **Edit > Preferences > Add-ons**.
3. Open the drop-down menu (**˅**) in the top-right corner and choose **Install from Disk...**. Select the zip file.
4. Enable **BRaaS-HPC-PYNARIComposer** (category Render).

To update, remove the old version in **Edit > Preferences > Add-ons**, restart Blender and install the new zip.

### Add-on Preferences

- **Remote Access (Required BRaaS-HPC addon)**
  - **Enable Remote Access**: file and directory paths of the nodes are paths on the cluster. The **Remote** panel lets you browse the cluster.
- **pynari on the Cluster (Required BRaaS-HPC addon)**: the cluster and the directory where pynari is installed; see [Installing pynari on the Cluster](#installing-pynari-on-the-cluster).
- **MCP Server (LLM control of the node editor, localhost only)**: see [MCP Server (LLM Control)](#mcp-server-llm-control).

## How to Use

### Getting Started

1. **Create a new editor area** or change an existing one to **Node Editor**.
2. **Select "PYNARI Composer"** from the tree type drop-down (the default is "Shader Editor").
3. **Open the sidebar** (press `N`) and select the **PYNARI** tab.

### Basic Workflow

#### 1. Set Up the Core Structure

Every PYNARI scene needs these nodes:

- **Output node** (**PILImage** or **BRAAS HPC Output**): the ANARI device and where the image goes
- **Frame**: the image size; it takes the camera, the world and the renderer
- **Camera**: the viewpoint
- **Renderer**: the rendering settings
- **World**: all scene objects

**Example basic setup:**
```
[Camera] ──→ [Frame] ──→ [PILImage]
[Renderer] ──→ [Frame]
[World] ──→ [Frame]
```

#### 2. Add Scene Content

The **World** node has the inputs **Surfaces**, **Volumes**, **Lights** and **Instances**. Each takes several links.

- **Surface**: a geometry with a material
- **Volume**: a spatial field with a transfer function
- **Light**: a light source
- **Group** and **Instance**: a Group collects surfaces, volumes and lights; an Instance places a Group with a translation, rotation and scale (**Blender Instance** uses the transform of a Blender object)

**Example with geometry:**
```
[Sphere Geometry] ──→ Surface.Geometry
[Matte Material]  ──→ Surface.Material
[Surface]         ──→ World.Surfaces
[Point Light]     ──→ World.Lights
```

**Example with an instance:**
```
[Surface] ──→ [Group] ──→ [Instance] ──→ World.Instances
```

#### 3. Configure Node Properties

- **Select a node** by clicking on it.
- **Set values** in the node and on its unlinked inputs: positions, colors, file paths, rendering settings.
- Some nodes hide extra inputs until you enable a switch, for example **Advanced** (Renderer, Physically Based Material) or **Attributes** (geometry nodes).

#### 4. Generate Code

**Option A - Full tree:**
1. Click **Generate Tree Code** in the **PYNARI Composer** panel.
2. The script is written into the text block `<tree>_code_tree.py`. Open it in Blender's Text Editor.

**Option B - Selected nodes (Auto Generate):**
1. Enable **Auto Generate Node Code** in the **PYNARI Composer** panel.
2. Set **Auto Generate Node Code FPS** (1-30) for the update rate.
3. Select nodes. Their code is updated in the text block `<tree>_code_node.py` while you change values.
4. **Generate Node Code** does the same once, for the active node.

This code only changes objects that exist already. To add or remove nodes while a server is running, use **Apply Scene** (see [Changing the Scene of a Running Server](#changing-the-scene-of-a-running-server)).

#### 5. Run the Script

The generated script can be:
- **Run** with Python where pynari is installed: `python3 <tree>_code_tree.py`
- **Saved** to a `.py` file from the Text Editor
- **Run on a cluster** with BRaaS-HPC (see [Rendering on a Cluster](#rendering-on-a-cluster-braas-hpc))

The output node sets the ANARI library: **Library Name** `default` uses the `ANARI_LIBRARY` environment variable. Set it, for example, to `barney`, `barney_cpu`, `visrtx` or `helide`.

### Example: Simple Sphere Scene

1. **Add nodes** (`Shift + A`):
   - Output > PILImage
   - Frame > Frame
   - Cameras > Perspective Camera
   - Render > Renderer
   - Scene > World
   - Scene > Surface
   - Geometry > Sphere Geometry
   - Materials > Matte Material
   - Lights > Point Light

2. **Connect nodes:**
   ```
   [Perspective Camera] ──→ Frame.Camera
   [Renderer] ──→ Frame.Renderer
   [World] ──→ Frame.World
   [Frame] ──→ PILImage.Frame

   [Sphere Geometry] ──→ Surface.Geometry
   [Matte Material] ──→ Surface.Material
   [Surface] ──→ World.Surfaces
   [Point Light] ──→ World.Lights
   ```

3. **Configure:**
   - Sphere Geometry: link an array of sphere centers to **NP Vertices** (for example from a **Numpy Array Script** node) and set **Radius**.
   - Perspective Camera: set **Position** and **Direction** so that the camera looks at the spheres.
   - PILImage: **Library Name** `default` (uses `ANARI_LIBRARY`), **Name** `output.png`.

4. **Generate and run:**
   - Click **Generate Tree Code**.
   - Save the text block `<tree>_code_tree.py` and run it: `python3 <file>.py`.

Click **Auto Layout** in the **PYNARI Composer** panel to arrange the nodes in columns.

## GUI Description

### Node Editor

- **Add menu** (`Shift + A`): the nodes by category (see [Node Reference](#node-reference))
- **Links**: drag from an output socket to an input socket. A link between different socket types shows red sockets, and the code generation stops with an error.

### Sidebar (PYNARI Tab)

**PYNARI Composer** panel:
- **Generate Tree Code**: writes the whole script into `<tree>_code_tree.py`
- **Active Node**: the name of the selected node
- **Auto Generate Node Code FPS** and **Auto Generate Node Code**: code of the selected nodes, updated continuously
- **Generate Node Code**: code of the active node into `<tree>_code_node.py`
- **Auto Layout**: arranges the nodes in columns by their links. Branches (surfaces, volumes, lights) are put into frames. Frames you made yourself are kept.

**Running Server** panel (trees with a **BRAAS HPC Output** node): **Apply Scene**, **Reload Data**, **Auto Apply**, **Delay** and **Release Old Scene First**. See [Changing the Scene of a Running Server](#changing-the-scene-of-a-running-server).

**Python Modules** panel (closed by default): the Python modules the script needs and their installation on the cluster. See [Python Modules on the Cluster](#python-modules-on-the-cluster).

**pynari on the Cluster** panel (closed by default): installs pynari with Barney on a cluster and shows the state of the installation. See [Installing pynari on the Cluster](#installing-pynari-on-the-cluster).

**MCP Server (LLM)** panel: the state of the MCP server and buttons to copy the client configuration. See [MCP Server (LLM Control)](#mcp-server-llm-control).

**Remote** panel (with **Enable Remote Access**): browse the directories of the cluster of the active BRaaS-HPC preset and pick a file or directory for the active node.

### Text Blocks Written by the Add-on

| Text block | Written by | Content |
|---|---|---|
| `<tree>_code_tree.py` | Generate Tree Code | The full script |
| `<tree>_code_node.py` | Generate Node Code, Auto Generate | Code of the selected nodes |
| `<tree>_code_scene.py` | Apply Scene, Auto Apply | The whole scene for a running server (do not edit it: the server ignores a changed text) |
| `<tree>_requirements.txt` | Generate Tree Code, Write requirements.txt | pip requirements of the script |
| `<tree>_mpi_job.sh` | Generate Tree Code (with MPI) | Example job script (Slurm or PBS) |
| `<tree>_python_modules.log` | Install / Check Python Modules | Output from the cluster |
| `pynari_install_<cluster>.log` | Install pynari, Check Installation | State, errors and the end of the build log |

### Node Socket Types (Color-Coded)

- **Frame** - Orange-red
- **Camera** - Yellow
- **Renderer** - Orange
- **World** - Blue
- **Group** - Green
- **Instance** - Purple
- **Surface** - Cyan
- **Geometry** - Light blue
- **Material** - Pink
- **Light** - Light yellow
- **Volume** - Violet
- **Spatial Field** - Light green
- **Sampler** - Lilac
- **Numpy Array** - Amber
- **Object** - Gray (compatible with any socket)
- **VTK** - Green

Connections are only valid between matching socket types.

### Keyboard Shortcuts

Standard Blender node editor shortcuts apply:
- `Shift + A` - Add node menu
- `X` or `Delete` - Delete selected nodes
- `G` - Move selected nodes
- `Ctrl + C` / `Ctrl + V` - Copy/Paste nodes
- `Shift + D` - Duplicate selected nodes
- `Ctrl + Right Click + Drag` - Cut connections
- `F` - Create link between selected nodes
- `N` - Show or hide the sidebar

## Node Reference

Inputs whose name starts with **NP** take NumPy arrays (Numpy Array sockets).

| Category | Nodes |
|---|---|
| **Output** | PILImage, BRAAS HPC Output |
| **Frame** | Frame |
| **Scene** | World, Group, Instance, Blender Instance, Surface |
| **Cameras** | Perspective Camera, Orthographic Camera, Omnidirectional Camera, Blender Camera |
| **Render** | Renderer |
| **Geometry** | Triangle, Sphere, Cylinder, IsoSurface, Cone, Curve, Quad Geometry |
| **Materials** | Matte, Physically Based, NVISII, Glass, Blender Material |
| **Lights** | Directional, Point, Spot, Quad, HDRI Light |
| **Volumes** | Transfer Function 1D Volume, Principled Volume, Color Ramp, Blender Color Ramp, Structured Regular Field, Unstructured Field, NanoVDB Field, Block Structured Field |
| **Samplers** | Image1D, Image2D, Image3D, Transform, Primitive Sampler |
| **Read Input** | Read PolyData (PyVista), Read Volume Data (PyVista), Read Unstructured Data (PyVista), Read CZI Volume (czifile), Read Volume (scikit-image), Read Volume (PIL), Read Volume (SimpleITK), Read RAW Volume, Read Volume (OpenVDB), Read NanoVDB |
| **Utility** | Object Script, Numpy Array Script |
| **Input** | String Value, Float Value, Float Vector 2D Value, Float Vector 3D Value, Int Value |
| **Math** | Int Math, Float Math, Vector Math, Dimension to Spacing, Find Min Max |
| **VTK** | VTK Tree (see [VTK Pipelines](#vtk-pipelines)) |

### Output Nodes

- **PILImage**: renders one image and saves it (**Path**, **Name**). **Background**: *Rendered* keeps the image as rendered; *Color* puts the image over **Background Color** (useful with a transparent background and an HDRI Light).
- **BRAAS HPC Output**: an interactive render loop for the BRaaS-HPC RenderEngine (see [Rendering on a Cluster](#rendering-on-a-cluster-braas-hpc)). **Use GPUJPEG** compresses the transferred images.
- Both have **Library Name**, **Device Name** and **MPI (data parallel)** (see [MPI Data-Parallel Rendering](#mpi-data-parallel-rendering)).

### Cameras

- **Perspective Camera**: **Fovy** (radians), **Aspect**, depth of field with **Focus Distance** and **Aperture Radius** (0: off).
- **Orthographic Camera**: **Height** of the view and **Aspect**.
- **Omnidirectional Camera**: an equirectangular panorama around the position.
- **Blender Camera**: the active camera of the Blender scene.
- **Image Region** (perspective, orthographic, omnidirectional): the part of the image plane that is rendered, as x0, y0, x1, y1 (0, 0, 1, 1 is the whole image). Use it for a crop or a tile. It needs a pynari version with `setParameterRaw()`.

### Renderer

**Type** (`default`, `scivis`, `pathtracer`, ...), background color or gradient (**Background Gradient**, **Background1**, **Background2**), **Pixel Samples**, **Ambient Radiance** and **Denoise**.

With **Advanced**: **Sample Limit**, **Max Bounces**, **Max Diffuse Bounces**, **Max Glossy Bounces**, **Max Transmission Bounces**, **Clamp Direct**, **Clamp Indirect**, **Volume Multi Scatter**, **Max Volume Bounces**, **Upscale** and **Fade Out Denoiser**. The value -1 (0 for the clamps) keeps the default of the device.

### Geometry

- **Triangle** and **Quad Geometry**: **NP Vertices**, **NP Indices**, **NP Normals**, **NP Colors**, **NP Tex Coords**.
- **Sphere**, **Cylinder**, **Cone** and **Curve Geometry**: **NP Vertices**, **NP Indices**, a radius per primitive (**NP Radiuses**) or one **Radius**, and **NP Colors**.
- **IsoSurface Geometry**: the surface of a spatial field at the **Isovalue**.
- **Attributes** (all geometry nodes except IsoSurface): shows the inputs **NP Attribute 0** to **NP Attribute 3**. **Attributes Per** sets whether they hold one value per *Vertex* or per *Primitive*. Samplers and material colors can read them. **NP Tex Coords** is attribute 0.
- **NP Tangents** (Triangle and Quad Geometry, shown with **Attributes**): vertex tangents for normal maps.

### Materials

- **Matte Material**: a diffuse color.
- **Physically Based Material**: base color, metallic, roughness, specular, transmission, IOR, emissive.
  - **Normal Sampler**: a normal map (an Image2D Sampler with a tangent-space normal texture).
  - **Advanced** shows occlusion, clearcoat, clearcoat roughness, **Clearcoat Normal Sampler**, sheen, attenuation, thickness, iridescence and diffuse transmission. They are set only when changed from the default.
- **NVISII Material**: a Disney principled BSDF (subsurface color, specular tint, anisotropy, sheen, clearcoat gloss, specular transmission, flatness, ...).
- **Glass Material**: **IOR** and **Attenuation Color**.
- **Blender Material**: a Physically Based Material with the values of the Principled BSDF of a Blender material, taken when the code is generated. Emission is the emission color times the emission strength. Specular IOR level, specular tint, coat and sheen are converted too.

Material options:
- **Color Source** (Matte, Physically Based, NVISII): where the color comes from. *Value / Sampler* uses the color input or a linked sampler; *Geometry Color* uses **NP Colors** of the geometry; *Attribute 0-3* use a geometry attribute.
- **Alpha Mode**: *Auto* (blend when the opacity is below 1), *Not Set*, *Opaque*, *Blend*, *Mask* (with **Alpha Cutoff**).
- **Textures**: link an **Image2D Sampler** to **Color Sampler** (Matte) or **Base Color Sampler** (Physically Based, NVISII). The geometry needs **NP Tex Coords**.

### Lights

- **Directional Light**: unit *Irradiance* or *Radiance*.
- **Point Light** and **Spot Light**: unit *Intensity* or *Power*. The spot light has **Opening Angle** and **Falloff Angle**.
- **Quad Light**: a rectangle (**Position**, **Edge 1**, **Edge 2**); unit *Intensity*, *Power* or *Radiance*.
- **HDRI Light**: an environment light from an equirectangular image (**NP Radiance**, linear RGB). With **Visible** off, it lights the scene but is not seen as the background.

### Volumes and Spatial Fields

Spatial fields (link them to a volume node or to an IsoSurface Geometry):
- **Structured Regular Field**: a regular grid (**NP Volume Data**, **Origin**, **Spacing**, **Filter**).
- **Unstructured Field**: cells of an unstructured grid, with vertex data or cell data (**Use Vertex Data**).
- **NanoVDB Field**: a grid of a NanoVDB file (from **Read NanoVDB**).
- **Block Structured Field**: adaptive mesh refinement (AMR) data: block origins, dimensions, levels and the cell values.

Volume nodes:
- **Transfer Function 1D Volume**: colors (**NP Colors**), **Opacity**, **Unit Distance**, value **Range**, **Anisotropy**, **Scattering Albedo**.
- **Principled Volume**: like the Principled Volume of Cycles: scattering colors (**NP Colors**), **NP Opacities**, **Anisotropy**, emission (**Emission Strength**, **NP Emission Map**, or **Emission from Colors**). It needs Barney built with multiple scattering and **Volume Multi Scatter** on in the Renderer (**Advanced**).
- **Color Ramp**: five color stops (position and RGBA color) for **NP Colors**. The ramp is sampled at **Samples** evenly spaced positions from 0 to 1, so **NP Colors** has **Samples** RGBA colors. **Interpolation**: *Linear*, *Constant* (the color of the last stop at or before the position) or *Ease* (smooth), like the Color Ramp of Blender. The stops are sorted by position; before the first and after the last stop the ramp has the color of that stop.
- **Blender Color Ramp**: samples the first Color Ramp node of a Blender material.

### Samplers

- **Image1D Sampler**: a color map of a geometry attribute (**Input**, **Value Range**).
- **Image2D Sampler**: a 2D texture (**NP Image**, **Filter**, **Wrap Mode**, **Texture Coordinates**).
- **Image3D Sampler**: a 3D texture, for example a volume looked up at the positions on a surface (**Scale**, **Offset**).
- **Transform Sampler**: a geometry attribute transformed by a 4x4 matrix plus an offset.
- **Primitive Sampler**: one value per primitive from **NP Array**, for example a color per triangle.

### Working with Data Files

| Node | Files |
|---|---|
| Read PolyData (PyVista) | `.obj`, `.stl`, `.ply`, `.vtp`, `.gltf`, `.glb`, `.off`, ... |
| Read Volume Data (PyVista) | `.vti`, `.vtr`, `.vts`, `.vtk` |
| Read Unstructured Data (PyVista) | `.vtu` |
| Read CZI Volume (czifile) | `.czi` (Zeiss microscopy) |
| Read Volume (scikit-image) | `.tif`, `.tiff` |
| Read Volume (PIL) | multi-frame images (TIFF stacks) |
| Read Volume (SimpleITK) | `.nii`, `.nii.gz`, `.nrrd`, `.mha`, `.mhd`, `.dcm` |
| Read RAW Volume | raw binary data (**Data Type**, **Endianness**) |
| Read Volume (OpenVDB) | `.vdb` |
| Read NanoVDB | `.nvdb` (uncompressed) |

The files are read by the generated script, not by Blender. With **Enable Remote Access** the paths are paths on the cluster. When the script contains paths of the Windows workstation (for example local files with **Enable Remote Access** off), **Generate Tree Code** warns and the script starts with a comment that lists them: they do not exist on the cluster (Linux).

### Script Nodes

**Object Script** and **Numpy Array Script** add your own Python code to the script. Select a Blender text block in the node.

The script of a **Numpy Array Script** node is the body of a function named after the node (for example `numpy_array_script_np()`); it returns the array. Every input linked to the node calls this function.

**Python Requirements** of a script node (shown in the **Python Modules** panel when the node is active) adds the pip packages the code needs, for example `scipy, h5py>=3`.

### Math and Utility Nodes

- **Int Math**, **Float Math**, **Vector Math**: arithmetic on values
- **Dimension to Spacing**: spacing of a volume from its dimensions
- **Find Min Max**: the value range of an array

## Rendering on a Cluster (BRaaS-HPC)

1. Install and set up the **BRaaS-HPC** add-on (cluster preset, SSH access).
2. Enable **Enable Remote Access** in the preferences of this add-on. File nodes now take paths on the cluster; the **Remote** panel lists the cluster directories.
3. Install pynari with Barney on the cluster (**pynari on the Cluster** panel, see [below](#installing-pynari-on-the-cluster)).
4. Install the Python modules of your tree on the cluster (**Python Modules** panel).
5. Choose an output node:
   - **PILImage**: the script renders one image into a file on the cluster. Run it in a job.
   - **BRAAS HPC Output**: the script runs an interactive render loop. Run it as a PYNARI command of **BRaaS-HPC-Interactive** and view it in the 3D viewport (rendered shading) with the **BRaaS-HPC RenderEngine**. Use **Library Name** `default`, so that the `ANARI_LIBRARY` of the cluster environment is used.

The render loop follows the view of the Blender viewport: perspective and orthographic views (an orthographic camera is used for orthographic views).

Note: the script generated by the BRAAS HPC Output node executes Python commands received from the BRaaS-HPC RenderEngine connection. Keep that port reachable only through the SSH tunnel.

### Changing the Scene of a Running Server

The server can replace its whole scene, so you can add, remove and relink any nodes without starting it again:

1. Start the server with the script from **Generate Tree Code**, and start the interactive rendering in Blender (BRaaS-HPC-RenderEngine).
2. Change the tree.
3. Click **Apply Scene** in the **Running Server** panel. The scene is written into `<tree>_code_scene.py`, which is set as the **Command Script** of BRaaS-HPC-RenderEngine and sent to the server.

- **Auto Apply** applies the scene when the tree has not changed for the **Delay**. An incomplete tree is not sent. Only one tree can use it.
- **Reload Data** makes the whole scene again and reads all data files again.
- **Release Old Scene First**: normally the old and the new scene are in memory together for a moment. With this option the server releases the old objects first (data read from files stays in the main memory). Use it for scenes that fill the GPU memory.

How the server updates the scene:
- Nodes with unchanged inputs keep their results. This includes VTK nodes: when you change a contour value, the reader before it does not run again. VTK writers always run.
- A data file is read again only when the file changed. The server checks the file set in the node. When only another part of the data changed (e.g. the `.raw` file of an `.mhd`, a piece of a `.pvtu`, a DICOM directory), or when only the data changed and not the tree, use **Reload Data**.
- If the new scene has an error, the server keeps the current scene. The error is in `command.log` of the job. An error reported by a VTK node (e.g. a missing file) counts as an error of the scene.
- The image stands still while the server reads new data.

Start the server again after changing the library, the device, the port, **Use GPUJPEG** or the MPI settings, and also when it was started with a script from an older version of the add-on. The add-on tells you: **Restart server** is shown on the output node and, with the reasons, in the **Running Server** panel, and **Apply Scene** reports a warning. MCP tools return `server_restart_required` with `restart_reasons`.

The settings are compared with the script the server was started with (BRaaS-HPC-Interactive). For a server that was started in another way, or by an older version of BRaaS-HPC-Interactive, they are compared with the script generated last.

## Installing pynari on the Cluster

The add-on downloads and builds everything the generated scripts need on the cluster: ANARI-SDK, Barney, pynari and the BRaaS-HPC RenderEngine library (with GPUJPEG). Available for:

| Cluster | Script | Renderer |
|---|---|---|
| JUPITER (GH200) | `scripts/jupiter/build_pynari.sh` | Barney OptiX (`barney`), with MPI |
| Polaris (A100) | `scripts/polaris/build_pynari.sh` | Barney OptiX (`barney`), with MPI (Cray MPICH) |
| LUMI-G (MI250X) | `scripts/lumi/build_pynari.sh` | Barney CPU (`barney_cpu`), with MPI (Cray MPICH); Visionaray CPU (`visionaray`) and HIP (`visionaray_hip`) |
| Aurora (Intel GPU Max) | `scripts/aurora/build_pynari.sh` | Barney CPU (`barney_cpu`), with MPI (MPICH); CyclesPhi (`cycles`) on the GPU (SYCL) or CPU, selected with `CYCLES_ANARI_USE_GPU=ONEAPI` (default) or `CPU`; Photon CPU (`photon`) and SYCL (`photon_sycl`) |

### From Blender

1. Set up the cluster preset in the **BRaaS-HPC** add-on, including its **Project Dir**.
2. Open the **pynari on the Cluster** panel (sidebar **PYNARI** tab, or the add-on preferences).
3. **Cluster**: select one of the enabled BRaaS-HPC presets.
4. **Install Directory**: where pynari is installed on this cluster (about 1.5 GB). It is stored for each preset. Nothing is installed into the home directory; such a path is refused. Empty: `braas-hpc-interactive-sw` next to the BRaaS-HPC-Interactive scripts, or `<Project Dir>/<user>/braas-hpc-interactive-sw` when those scripts are in the home directory.
5. Click **Install pynari** and confirm the dialog. **Update Sources** downloads the newest sources, **Clean Build** compiles everything again.

The build runs in the background on the login node (about 6 minutes on JUPITER). Blender can be used or closed meanwhile. The panel shows the state and updates it every 20 seconds while the SSH connection is open; **Check Installation** reads it at any time:

- *The build is running in the stage ...*
- *Installed and tested*: the last stage rendered a test image on the GPU. On a login node without a GPU it only loads the modules.
- *The installation failed in the stage ...*, with the first error lines of that stage. The end of the log is in the text block `pynari_install_<cluster>.log`, the full log is `<directory>/build.log` on the cluster.

After an error, click **Install pynari** again: finished parts are not built again.

### pynari Server

The pynari server of BRaaS-HPC-Interactive looks for `braas-hpc-interactive-sw` next to its own scripts. With another install directory, the add-on makes a link there. This is not possible when the scripts are in the home directory (the default `~/braas-hpc-interactive`). The panel then shows a warning: set **Scripts remote path** in the BRaaS-HPC-Interactive preferences to a directory of the project, for example `<Project Dir>/<user>/braas-hpc-interactive`, and install the scripts again.

### By Hand

On a login node of the cluster:

```
bash scripts/jupiter/build_pynari.sh /e/project1/<project>/<user>/braas-hpc-interactive-sw
source /e/project1/<project>/<user>/braas-hpc-interactive-sw/env.sh
```

`build_pynari.sh -h` lists the options, the stages and the variables for other repositories and branches.

## MPI Data-Parallel Rendering

With MPI, several MPI ranks run the same script. Each rank builds the whole scene (camera, materials, lights), but only its part of the data. Barney renders the parts of all ranks together, and rank 0 gets the image. Use it when the data is too large for one GPU or one node.

### Settings

Enable **MPI (data parallel)** in the output node (PILImage or BRAAS HPC Output):

- **Partitioning**: how geometries are split among the ranks:
  - *Spatial* (default): primitives sorted along the longest axis, then split into equal parts. Each rank gets a compact part.
  - *Chunks*: equal parts in the order of the arrays.
  - *Round Robin*: primitive i goes to rank i % ranks. Balanced, but every part spans the whole geometry.
- **Scheduler**: the batch system of the cluster, for which the example job script is written: *Slurm* (default; `sbatch`, `srun`) or *PBS* (PBS Pro, `qsub`, `mpiexec`; for example ALCF Polaris and Aurora).
- **Ranks**, **Nodes**, **CPUs per Rank** (0: not set), **Walltime [min]**: resources of the example job script.
- **Account**, **Queue** (optional): the project charged for the job and the partition (Slurm) or queue (PBS). When empty, give them when you submit the job.
- **Environment**: a command that sets up the job environment, for example `source <dir>/env.sh`. It is written into the job script.

### How the Data Is Split

- **Structured Regular Field**: slabs along the longest axis. Neighbouring slabs share one layer of values, so there is no gap between them.
- **Unstructured Field**: its cells, by the **Partitioning** setting.
- **Block Structured Field (AMR)**: its blocks, by the **Partitioning** setting.
- **Triangle, Quad, Sphere, Cylinder, Cone, Curve Geometry**: their primitives, by the **Partitioning** setting.
- **NanoVDB Field**: not split; every rank renders the whole grid.
- **PILImage**: rank 0 saves the image. **BRAAS HPC Output**: rank 0 talks to Blender and sends the camera to the other ranks.

### Running

**Generate Tree Code** also writes the example job script `<tree>_mpi_job.sh` for the selected **Scheduler**. Save both text blocks on the cluster and submit the job. Without **Account** and **Queue**, give them on the command line.

Slurm:

```
sbatch -A <project> -p <partition> <tree>_mpi_job.sh <tree>_code_tree.py
```

The Slurm job runs `srun ... python3 -m mpi4py <script>`.

PBS:

```
qsub -A <project> -q <queue> -v SCRIPT=<tree>_code_tree.py <tree>_mpi_job.sh
```

The PBS job requests `-l select=<nodes>:ncpus=<ranks per node x CPUs per rank>:mpiprocs=<ranks per node>` and `-l walltime`, changes to the submit directory and runs `mpiexec -n <ranks> --ppn <ranks per node> [--depth=<CPUs per rank> --cpu-bind depth] python3 -m mpi4py <script>`. Without `-v SCRIPT=...` it runs `<tree>_code_tree.py`. Some clusters also need the file systems of the job, for example `qsub -l filesystems=<fs1>:<fs2> ...`.

With `python3 -m mpi4py`, an error on one rank stops all ranks. In MPI mode the **Device Name** `default` becomes the Barney device `mpi`.

### Requirements

- Barney built with MPI support (`BARNEY_MPI=ON`). pynari installed by the add-on has it; set **Environment** to `source <install directory>/env.sh`.
- `mpi4py` built with the MPI of the cluster. The add-on only checks it; it does not install it.

## Python Modules on the Cluster

The generated script needs Python modules on the cluster, for example `vtk` for VTK nodes or `pyvista` for the PyVista readers. The add-on finds them from the nodes and installs them into a Python virtual environment (venv) on the cluster.

### Python Modules Panel

Sidebar **PYNARI** tab > **Python Modules**:

- **Requirements of the nodes**: the packages of the nodes linked to the output node. Packages marked *(cluster)* come from the cluster environment (`pynari`, `numpy`, `mpi4py`, the BRaaS-HPC RenderEngine module, `openvdb`). They are only checked, never installed.
- **Extra Requirements**: more pip packages, for example `h5py, scipy>=1.10`.
- **Venv Path**: the venv directory on the cluster. Empty: `<Project Dir of the BRaaS-HPC preset>/<user>/pynari-venv`.
- **Environment Script**: a script sourced before Python starts (cluster modules, pynari). Empty: `env.sh` of the pynari installed by the add-on, else of `braas-hpc-interactive-sw` (`$BRAAS_HPC_INTERACTIVE_SW`, next to the BRaaS-HPC-Interactive scripts, in the project directory or in the home directory).
- **Python**: the Python command of the cluster (default `python3`).
- **Check Modules in Script**: the script first checks the modules, prints the missing ones and stops.
- **Use Venv in Script**: the script adds the venv to its module path, like an activated venv.
- **Install Python Modules**, **Check Python Modules**, **Write requirements.txt**.

### Installing

1. Select the cluster preset in the BRaaS-HPC add-on.
2. Click **Install Python Modules**. A dialog shows the cluster, the venv, the environment script and the packages. Enable **Recreate Venv** to make the venv again (for example after the Python of the cluster changed).
3. Click **Install**. pip runs on the login node of the cluster. **Blender does not respond until pip finishes**; this can take several minutes.
4. The result is shown in the status bar. The output is in the text block `<tree>_python_modules.log`.

**Check Python Modules** checks the modules in the venv and changes nothing.

### How It Works

- The venv is made with `--system-site-packages`, so the packages of the cluster environment (for example pynari and numpy) stay visible.
- pip runs with constraints that keep the versions of the packages the cluster already provides. Installing `vtk` therefore does not pull a newer `numpy` into the venv that would hide the `numpy` of the cluster. If a package needs a newer version of a cluster package, add that package with its version to **Extra Requirements**; packages you name are not pinned.
- **Generate Tree Code** writes `<tree>_requirements.txt` next to the script.
- The install log on the cluster is `<venv>.install.log`.

## VTK Pipelines

VTK nodes are not listed among the PYNARI nodes. They have their own editor:

1. Add a **VTK > VTK Tree** node to the PYNARI Composer tree and click **New** in the node. This creates a VTK tree (node editor type **PYNARI VTK**) with a **Group Input** and a **Group Output** node.
2. Click **Edit VTK Tree** to open it. The add menu of this editor has the VTK nodes, sorted by VTK class group (Sources, Readers, Writers, Filters with 1 input, 2 inputs or multiple ports, Transforms, Implicit and Parametric Functions, Integrators), the **To Numpy** converter nodes, and the **Group** and **Layout** nodes.
3. Define the inputs and outputs of the VTK tree in the sidebar **Group** tab. Socket types: **Numpy Array Socket** (NumPy arrays, for example from the *To Numpy* nodes) and **PBVTK Node Socket** (a VTK output port or VTK object, to pass a VTK pipeline between VTK Tree nodes). The VTK Tree node gets the same inputs and outputs, and keeps its links when sockets are renamed or reordered. **Update Sockets** in the node refreshes them.
4. Back in the PYNARI tree (sidebar **PYNARI** tab > **PYNARI VTK** > *Used by*, or the editor type menu), link the outputs of the VTK Tree node, for example *NP Vertices* and *NP Indices* to a Triangle Geometry.

The VTK filters run in the generated script, not in Blender. The same VTK tree can be used by several VTK Tree nodes; the variables of each use get the name of the VTK Tree node as prefix. Code is generated for the nodes the Group Output depends on and for writers; unconnected and muted nodes are skipped. **Generate VTK Code** in the sidebar of the VTK editor writes the code of the VTK tree alone into a text block.

### To Numpy Converters

| Node | Outputs | Use with |
|---|---|---|
| VTK PolyData to Numpy | NP Vertices, NP Indices, NP Normals, NP Scalars, NP Cell Scalars | Triangle Geometry |
| VTK PolyData Lines to Numpy | NP Vertices, NP Indices, NP Scalars | Curve Geometry (for example stream lines) |
| VTK Image Data to Numpy | NP Volume, NP Dimensions, NP Spacing, NP Origin | Structured Regular Field |
| VTK Unstructured Grid to Numpy | NP Points, NP Cells, NP Cell Types, NP Scalars, NP Cells Indexes, NP Cells Index First | Unstructured Field |
| VTK Structured Grid to Numpy | NP Points, NP Dimensions, NP Scalars | |

- **VTK PolyData to Numpy** splits polygons and triangle strips (for example the output of a tube filter) into triangles. **NP Scalars** are the point scalars (for example for **NP Attribute 0** and an Image1D Sampler). **NP Cell Scalars** are the cell scalars, one value per triangle (use **Attributes Per** *Primitive*).
- **VTK Image Data to Numpy** returns the volume in the (Z, Y, X) order of the Structured Regular Field. **NP Origin** is the position of the first point, so images whose extent does not start at 0 are placed correctly.
- **VTK Unstructured Grid to Numpy**: link **NP Points**, **NP Cells Indexes**, **NP Cells Index First** and **NP Cell Types** to the Unstructured Field.

### Special VTK Nodes

- **vtkTransform** has **Translate**, **Rotate** (degrees about X, Y and Z) and **Scale**.
- **vtkArrayCalculator** can use the point coordinates (`coordsX`, `coordsY`, `coordsZ`, `coords`) and the arrays of its input by their names, as in the ParaView Calculator.
- **vtkContourFilter** has a list of contour values (**NumberOfContours**).
- Append filters (for example **vtkAppendPolyData**, **vtkAppendFilter**) take several input links.

## MCP Server (LLM Control)

The add-on has a local server for the Model Context Protocol (MCP). An LLM application with MCP support (an MCP client) can then read and edit the node tree: create a scene, load a dataset, set materials and the camera, generate the code and look at the rendered image.

### Enabling the Server

1. Open **Edit > Preferences > Add-ons > BRaaS-HPC-PYNARIComposer**.
2. In the box **MCP Server (LLM control of the node editor, localhost only)**, enable **Enable MCP Server**.
3. Optional: change **Port** (default 9876) and enable **Start Automatically** (starts the server when Blender starts).
4. Click **Start MCP Server**. The box shows *Running: http://127.0.0.1:9876/mcp*.

A **Token** is generated when the server starts or when you copy it. **Copy Token** copies it; **New Token** makes a new one (clients must then be configured again).

The **MCP Server (LLM)** panel in the sidebar (PYNARI tab) shows the state, the number of requests, the last tool and the last error.

### Connecting a Client

- **Copy Config (HTTP)**: `mcpServers` JSON for clients that support Streamable HTTP. It contains the URL and the header `Authorization: Bearer <token>`.
- **Copy Config (stdio)**: `mcpServers` JSON for clients that can only start stdio servers. It uses the `mcp-remote` bridge, which needs Node.js (`npx`).

Paste the copied JSON into the MCP configuration of your client. The HTTP variant looks like this:
```
{
  "mcpServers": {
    "pynari-composer": {
      "type": "http",
      "url": "http://127.0.0.1:9876/mcp",
      "headers": {"Authorization": "Bearer <token>"}
    }
  }
}
```

### Tools

| Tool | What it does |
|---|---|
| `get_tree` | Describes the tree: nodes, links, set values and problems to fix |
| `get_node` | Details of one node: inputs, outputs and properties |
| `list_node_types` | Node types per category, with their inputs and outputs |
| `create_tree` | Creates a new empty tree |
| `create_scene` | Creates the missing base nodes (output, frame, camera, renderer, world) and links them |
| `add_node` | Adds a node, sets values and links it |
| `remove_node` | Removes a node |
| `connect` / `disconnect` | Adds or removes links |
| `set_property` | Sets node properties and input values |
| `write_script` | Writes Python code into a script node |
| `load_dataset` | Adds the reader and the whole chain for a data file (volume, unstructured grid, mesh or NanoVDB) |
| `set_material` | Sets the material of a surface (matte, pbr, glass, nvisii) |
| `set_camera` | Sets the camera position, direction, up vector and field of view |
| `frame_view` | Points the camera at the data |
| `auto_layout` | Arranges the nodes |
| `apply` | Generates the code of the tree and reports errors |
| `apply_scene` | Sends the whole scene to the running BRaaS-HPC server |
| `get_frame_image` | Returns the latest image (3D viewport, Render Result or the output file) |
| `inspect_remote_file` | Shows a file or directory on the cluster (needs BRaaS-HPC) |

You can undo the changes of the tools in Blender (one undo step per tool call).

### Security

- The server listens on 127.0.0.1 only. Other computers cannot connect.
- Every request needs the token. Requests with a foreign `Host` or `Origin` header (for example from a web page) are refused.
- The token is kept in the add-on preferences and is masked there. It is saved in `userpref.blend` together with the other preferences, so anyone who can read that file can use it: click **New Token** if it may have leaked. Do not share the copied client configuration.
- The tools can write Python code into script nodes. This code runs when you run the generated script, on your computer or on the cluster. Check the generated script before you run it.
- The tools cannot install Python modules: **Install Python Modules** works only from its dialog.
- Stop the server (**Stop MCP Server**) or disable **Enable MCP Server** when you do not use it.

## For Developers

### Writing Nodes

The work of a node is a normal Python function in its own file `templates/nodes/<function>.py` (for example `make_sphere_geometry`, `make_matte_material`, `read_pyvista_polydata`). The node itself (`generate_code()`) only adds a call of the function with its inputs; the generated script contains the definition of every function it uses once, before the code of the nodes:

```python
# templates/nodes/make_sphere_geometry.py (after "# --- template start ---")
def make_sphere_geometry(device, vertices=None, indices=None, radiuses=None, colors=None, radius=1.0, existing=None):
    geometry = existing if existing is not None else device.newGeometry('sphere')
    ...
    geometry.commitParameters()
    return geometry

# the node (base_nodes.py)
def generate_code(self, auto_gen_enabled=False):
    code = self.begin_code("Sphere Geometry")
    return self.call_function(code, 'make_sphere_geometry', self.get_var_name("Geometry"), auto_gen_enabled,
                              vertices=self.linked_var("NP Vertices"),
                              radius=self.get_input_value_or_linked("Radius"))

# generated script
sphere_geometry_geometry = make_sphere_geometry(device, vertices=points_np(), radius=0.2)
```

- `call_function()` adds `existing=<variable>` for the code of a single node (Auto Generate Code, Generate Node Code): the existing ANARI object is updated instead of creating a new one. `code.call(function, targets, ...)` calls functions that do not make an ANARI object, e.g. the readers (`a, b = read_pyvista_volume(...)`).
- Arguments that are `None` (unlinked optional inputs) are left out; `str` values are expressions (variables, `utility.py_str()` literals), numbers and tuples are written as literals. Text entered by the user must be passed through `utility.py_str()` (string literals) or `code.comment()`.
- A template function uses only its arguments, `np` and `pynari` (and imports other modules inside), so that it also works in the code of single nodes run by the render loop. Its names are reserved: a node of the same name gets the variable `<name>_`.
- Short code without an ANARI object (value and math nodes, Blender Color Ramp data, script nodes) is still written directly with `codegen.Code` (`add()` blocks with `$name` placeholders, `line()`, `comment()`).
- `self.linked_var("Input")` / `self.linked_vars("Input")` give the variables of the values linked to an input: the variable of the linked output socket (`<node>_<output socket>`); reroute nodes are skipped and a link between different PYNARI socket types raises an error.
- With the BRAAS HPC Output node, the results of the node functions are reused when the scene is replaced (`SceneServer.cached()`). A template function must therefore depend only on its arguments, and must not change the arrays it gets. Functions named `read_*` run again when a file in their arguments changes.
- Larger fixed parts of the script are Python files in `templates/` added with `code.template()`: the BRaaS-HPC render loop (`templates/braas_hpc_render_loop.py`), the scene of the render loop (`templates/braas_hpc_scene.py`), the MPI partitioning (`templates/mpi_data_parallel.py`) and the check of the Python modules (`templates/python_environment.py`).
- Python requirements of a node: the class attribute `python_requirements` (for example `("vtk>=9", ("scikit-image", "skimage"))`) or `NODE_REQUIREMENTS` in `python_modules.py`.

### Build Scripts for Other Clusters

1. Add `scripts/<cluster>/build_pynari.sh`. It must support the options of `scripts/jupiter/build_pynari.sh` that the add-on uses (`--detach`, `--update`, `--clean`, `--link`) and write `build.status`, `build.log` and `env.sh`.
2. Add the cluster name of the BRaaS-HPC preset to `CLUSTER_SCRIPTS` in `pynari_build.py`.

The add-on sends the script with the install command, so the cluster does not need this repository. `make_release.py` puts `scripts/` into the zip.

### VTK Nodes

The VTK nodes are generated for VTK 9.7.2 with the scripts in `generators/bvtk_nodes/` (run `populate_db.py` and then `generate.py` with the target VTK version installed; the output is written to `addons/braas_hpc_pynari_composer/bvtk_nodes/`).

# License
This software is licensed under the terms of the [GNU General Public License v3.0 or later](LICENSE) (GPL-3.0-or-later). The VTK node code (`addons/braas_hpc_pynari_composer/bvtk_nodes/` and `generators/bvtk_nodes/`) is derived from [BVtkNodes](https://github.com/tkeskita/BVtkNodes) and is licensed under the GNU General Public License v3.0 (see `generators/bvtk_nodes/LICENSE` and `generators/bvtk_nodes/CONTRIBUTORS.md`).


# Acknowledgement
This work was supported by the Ministry of Education, Youth and Sports of the Czech Republic through the e-INFRA CZ (ID:90254).


# Development
AI agent harnesses were used for selected development, testing, and optimization tasks.
