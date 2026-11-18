# Fluid Simulation for Computer Graphics (2nd edition)

- **Author:** Robert Bridson
- **Published:** A K Peters / CRC Press, 2015 (copyright 2016), 276 pages · ISBN 978-1-4822-3283-7
- **Link:** <https://www.routledge.com/Fluid-Simulation-for-Computer-Graphics/Bridson/p/book/9781482232837>
- **Source used:** ⚠️ **Not read for this extract.** The book is not freely available. This extract is written from knowledge of the book's standard material; the equations are the textbook incompressible-flow and PIC/FLIP equations, which are well established. Check chapter and page references against your copy.

## Summary

The standard reference for grid-based liquids in graphics. It covers the MAC (staggered) grid, advection, the pressure projection that makes flow incompressible, level-set surfaces, and, new in this edition, hybrid particle–grid methods (PIC/FLIP) and vortex methods.

## Key equations

**Incompressible Euler equations** (velocity $u$, pressure $p$, density $\rho$, gravity $g$):

$$\frac{\partial u}{\partial t} + u\cdot\nabla u + \frac{1}{\rho}\nabla p = g, \qquad \nabla\cdot u = 0$$

**Splitting per time step:** advect, add body forces, then project.

**Pressure projection.** Solve a Poisson equation for pressure so the updated velocity is divergence-free:

$$\nabla\cdot\left(\frac{\Delta t}{\rho}\nabla p\right) = \nabla\cdot u^{*}, \qquad u^{n+1} = u^{*} - \frac{\Delta t}{\rho}\nabla p$$

On the MAC grid this is a sparse, symmetric positive-definite system, usually solved with preconditioned conjugate gradient (the book uses Modified Incomplete Cholesky).

**Time-step limit (CFL).** The book allows up to about five cells of travel per step for semi-Lagrangian advection:

$$\Delta t \le \frac{5\,\Delta x}{u_{max}}$$

**PIC/FLIP blend.** After the grid update, each particle's velocity is a blend of the new grid velocity (PIC) and its old velocity plus the grid change (FLIP), with a small PIC fraction $\alpha$:

$$u_p \leftarrow \alpha\, u_{grid}(x_p) + (1-\alpha)\big(u_p + \Delta u_{grid}(x_p)\big)$$

**Boundary conditions:** free-slip solid walls set only the normal component, $u\cdot n = u_{solid}\cdot n$; the free surface sets $p = 0$.

## Takeaways for the grain solver

- **Liquids need a pressure solve; grains do not.** PBD grains resolve contacts locally. A FLIP liquid needs a global linear solve every step, which is the main extra cost and complexity of the phase 2 liquid if it goes the FLIP route rather than Position Based Fluids.
- **A small PIC fraction tames FLIP noise** at almost no cost.
- **Separate splitting steps** (advect, forces, project) mirror the PBD substep structure, so both methods can share the same per-frame driver.

## Cautions

- Written from knowledge, not from the book itself. The PIC fraction and CFL figures are typical values from the literature; confirm the exact recommendations in the relevant chapters.
