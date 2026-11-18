# Soil Mechanics and Plastic Analysis or Limit Design (the Drucker–Prager criterion)

- **Authors:** Daniel C. Drucker, William Prager
- **Published:** Quarterly of Applied Mathematics 10(2), 1952, pp. 157–165
- **Source used:** ⚠️ **The 1952 paper was not read** (not freely available). This extract uses the ANSYS theory page on classic Drucker–Prager plasticity (<https://ansyshelp.ansys.com/public/views/secured/corp/v261/en/ans_arch/arch_undclassicdp.html>), read in full. Its equations are images that did not survive text extraction, so the formulas below are the standard published forms that the page describes. **Verify the constants before implementing.**

## Summary

Drucker and Prager treated soil as a perfectly plastic material and applied limit design to slopes, foundation bearing capacity and retaining walls. Their yield criterion is a smooth cone that approximates the six-sided Mohr–Coulomb surface. It is still the standard pressure-dependent yield model for sand, soil, rock and concrete, and the one used in the 2016 MPM sand paper in this folder.

## Key equations

**Yield criterion.** With mean stress $\sigma_m$, deviatoric stress $s$, and material constants $\beta$ and $\sigma_y$:

$$\sigma_e = 3\beta\,\sigma_m + \sqrt{\tfrac12\, s : s} = \sigma_y$$

Higher confining pressure (more negative $\sigma_m$) allows more shear before yielding, unlike von Mises.

**Constants from friction angle $\phi$ and cohesion $c$** (outer cone, touching the outer corners of Mohr–Coulomb, as on the ANSYS page):

$$\beta = \frac{2\sin\phi}{\sqrt3\,(3 - \sin\phi)}, \qquad \sigma_y = \frac{6\,c\cos\phi}{\sqrt3\,(3 - \sin\phi)}$$

**Flow rule.** Plastic strain flows normal to a surface built with a dilatancy angle $\phi_f$:

- $\phi_f = \phi$: associated flow; the material expands as it yields.
- $\phi_f < \phi$: less expansion; $\phi_f = 0$: no volume change (non-associated).

The model in the ANSYS page is elastic–perfectly plastic: no hardening.

## Takeaways for the grain solver

- **Pressure-dependent shear strength is the defining property of sand.** In the PBD solver this appears naturally: the friction limit at each contact scales with how hard the grains press together (the overlap correction).
- **Dilatancy:** real sand expands slightly when sheared. Volume-preserving (non-associated) flow avoids unphysical swelling and is what the 2016 MPM sand paper uses.
- **Same constants as the UI.** Friction angle and cohesion are the two parameters artists need; the grain solver should expose exactly these.

## Cautions

- The ANSYS formulas could not be extracted as text; the constants above are the widely published outer-cone forms and must be checked against the page or the paper.
- Drucker–Prager is a continuum model; it describes many grains at once, not individual contacts.
