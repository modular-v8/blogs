# Animation guide

Use motion to teach one engineering behavior from the target section. Identify
the passage it supports and the difference the reader should see. If the motion
adds little, still propose a simple state comparison and recommend the image.

Storyboard before drawing. Name the initial state, the input or trigger, the
visible change, and the result. For each state, identify what moves, what stays
fixed, and the label or arrow that explains it. Use the same layout, viewpoint,
and scale across states. A comparison should isolate one variable at a time.
Skip decorative movement, arbitrary gauges, and camera motion.

Ground the mechanism in the draft and its references. Preserve the direction of
motion, causal order, and relevant part names. Use verified dimensions and
timings only. Label simplified diagrams and qualitative traces as schematic.
Where an unknown detail changes the mechanism, flag what needs verification
before implementation.

Follow these precedents when they fit the topic:
* blogs/toyota-e-cvt/index.html keeps the gearset fixed across named power-flow
  states. It highlights the active path and captions what changed.
* blogs/bmw-i3-tires/index.html keeps two tires side by side at a common scale
  across selectable scenarios. It changes the conditions while preserving the
  comparison.

Build only the approved storyboard. Use a responsive inline SVG with readable
labels and a caption. Prefer user-triggered steps with native keyboard controls.
The workflow supplies the blog-animation panel and loads assets/blog-animation.css.
Use the shared typography, spacing, and diagram colors. Put the diagram and
controls in a figure and use the shared diagram variables for SVG colors.
Mark animated and still versions with blog-animation__motion and
blog-animation__still. Verify controls and labels at mobile and desktop widths.
Preserve the component in the generated CUSTOM region on reruns.
