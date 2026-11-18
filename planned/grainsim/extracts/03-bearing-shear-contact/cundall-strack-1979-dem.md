# A Discrete Numerical Model for Granular Assemblies

- **Authors:** Peter A. Cundall, Otto D. L. Strack
- **Published:** Géotechnique 29(1), 1979, pp. 47–65 · DOI [10.1680/geot.1979.29.1.47](https://doi.org/10.1680/geot.1979.29.1.47)
- **Source used:** ⚠️ **Not read from the paper** (publisher paywall). This extract is written from knowledge of the paper's model, checked against the Wikipedia summary of the discrete element method (<https://en.wikipedia.org/wiki/Discrete_element_method>), which confirms that "grains interact with linear-elastic forces and Coulomb friction". **Verify every equation against the original before implementing.**

## Summary

The founding paper of the discrete element method (DEM), and the most-cited paper in Géotechnique. Each grain (a disc in the paper) is tracked individually. Contacts are springs in the normal and tangential directions, sliding is capped by Coulomb friction, and motion is integrated explicitly, one small time step at a time. The program (BALL) was validated against photoelastic measurements of force chains in disc assemblies.

## Key equations (as recalled)

**Normal contact force** from the overlap $\delta_n$ between two grains, with normal stiffness $k_n$:

$$F_n = k_n\,\delta_n$$

**Tangential (shear) force, built up incrementally.** Each step adds the tangential relative displacement $\Delta\delta_s$ at the contact, with shear stiffness $k_s$:

$$F_s \leftarrow F_s + k_s\,\Delta\delta_s$$

**Coulomb sliding limit.** With inter-grain friction angle $\phi_\mu$ and cohesion $c$, the shear force is capped:

$$\lvert F_s\rvert \le F_n \tan\phi_\mu + c$$

When the cap is reached the contact slides and $F_s$ is clamped to the limit. Below it the contact sticks, storing elastic shear.

**Damping.** Viscous dashpots proportional to relative velocity in both directions remove energy, so assemblies settle.

**Explicit integration** (central differences) per grain: forces give accelerations, accelerations give velocities, velocities give positions. Stability needs a time step well below the contact's natural period, roughly

$$\Delta t < 2\sqrt{m / k}$$

and practical codes use a safety factor of about 0.1–0.2 of that.

## Takeaways for the grain solver

- **The friction rule is the same one, in force form.** "Stick until the tangential force exceeds $\mu F_n$, then slide" is exactly the static/kinetic friction rule the grain solver applies to positions. The PBD form avoids the tiny time steps that stiff springs require.
- **Shear memory matters for piles.** DEM stores the accumulated tangential spring per contact. The PBD version gets the same effect within a substep, but not across substeps. If tall piles creep in testing, storing a per-contact tangential offset in the contact list is the fix.
- **Damping is needed for settling** in both methods; the grain solver's light velocity damping plays the dashpots' role.

## Cautions

- Recalled, not transcribed. The original uses 2D discs and its own sign conventions.
- Explicit DEM with realistic stiffness needs very small steps (microseconds for sand); this is why the concept sheet chose PBD.
