# Adaptive Tearing and Cracking of Thin Sheets

- **Authors:** Tobias Pfaff, Rahul Narain, Juan Miguel de Joya, James F. O'Brien
- **Published:** ACM Transactions on Graphics 33(4), SIGGRAPH 2014
- **Links:** <https://escholarship.org/uc/item/1mc8b47z> · project page `graphics.berkeley.edu/papers/Pfaff-ATC-2014-07`
- **Source used:** ⚠️ **Not read from the paper.** eScholarship blocked automated downloads and the Berkeley graphics site's certificate is invalid. This extract is written from knowledge of the paper and its abstract (via search results). **Verify every equation against the original before implementing.**

## Summary

The paper tears and cracks thin sheets (paper, foil, cork, vinyl, glass) with a triangle mesh that refines itself only where it is needed. Cracks run along refined regions near crack tips and high stress, and the mesh coarsens again where nothing more will break. It builds on the adaptive cloth remesher of Narain et al. (2012).

## Key ideas (as recalled; no equations transcribed)

- **Fracture criterion from principal stress.** A crack starts or grows at a vertex when the largest principal (tensile) stress there exceeds the material's toughness. The crack direction is perpendicular to that principal direction. The abstract notes this criterion avoids the mesh-size dependence of the 1999 separation tensor.
- **Stress-aware refinement.** The remesher refines where stress is high and near crack tips, so cracks can turn smoothly instead of following coarse triangle edges.
- **Coarsening after the fact.** Once a region can no longer crack, it is coarsened again, keeping the cost close to that of an uncracked sheet.
- **Crack speed limit.** Cracks advance in several small sub-steps per time step, which keeps them from jumping across many elements in one step.
- **Brittle and ductile sheets.** Plasticity lets sheets (foil, vinyl) bend and stretch permanently before tearing; brittle sheets (glass) crack without plastic flow.

## Takeaways for the grain solver

- **Thin layers need their own treatment.** A bread crust, a skin, or a peel is effectively a thin sheet. In a particle solver that means a one-particle-thick layer with in-plane bonds, which tears more cleanly than a solid block of particles.
- **Spend resolution where cracks run.** The particle analogue is to sub-divide or add particles near high bond stress. This is likely out of scope for version 1 but worth keeping in mind for food tearing.
- **Limit crack speed per substep.** Breaking at most one bond per particle per substep avoids whole regions shattering in one step, and keeps results more stable across substep counts.

## Cautions

- Recalled from the paper, not transcribed; no equations are given here for that reason.
- Adaptive remeshing is a large piece of infrastructure (ARCSim). It has no direct equivalent in a fixed-count GPU particle solver.
