# Contact Mechanics

- **Author:** K. L. Johnson
- **Published:** Cambridge University Press, 1985 (about 452 pages)
- **Link:** library record <https://find.library.upenn.edu/catalog/9977080545503681>
- **Source used:** ⚠️ **The book itself was not read** (not freely available). The Hertz equations below were checked against the Wikipedia article on contact mechanics (<https://en.wikipedia.org/wiki/Contact_mechanics>), which follows Johnson. The tangential (Mindlin) part is written from knowledge of the book. **Verify against the book before relying on exact factors.**

## Summary

The standard reference on how solids press and slide against each other. Its core is Hertz's theory of two elastic bodies in contact (1882) and the Cattaneo–Mindlin theory of tangential loading, where a contact partly sticks and partly slips. Chapters 7–9 cover contacts that transmit tangential stress.

## Key equations

**Effective radius and modulus** for two spheres (radii $R_1, R_2$; Young's moduli $E_1, E_2$; Poisson ratios $\nu_1, \nu_2$):

$$\frac{1}{R} = \frac{1}{R_1} + \frac{1}{R_2}, \qquad \frac{1}{E^*} = \frac{1-\nu_1^2}{E_1} + \frac{1-\nu_2^2}{E_2}$$

**Hertz contact between spheres** (overlap $d$, contact radius $a$, force $F$):

$$a = \sqrt{R\,d}, \qquad F = \tfrac43\,E^*\,R^{1/2}\,d^{3/2}$$

The force grows with overlap to the power 3/2, so contacts stiffen as they are pressed.

**Pressure across the contact patch**, peaking at the centre:

$$p(r) = p_0\left(1 - \frac{r^2}{a^2}\right)^{1/2}, \qquad p_0 = \frac{3F}{2\pi a^2} = \frac{1}{\pi}\left(\frac{6 F E^{*2}}{R^2}\right)^{1/3}$$

$$a^3 = \frac{3FR}{4E^*}, \qquad d = \frac{a^2}{R} = \left(\frac{9F^2}{16 E^{*2} R}\right)^{1/3}$$

**Tangential stiffness (Mindlin, recalled).** For a small tangential load with no slip, with shear moduli $G_1, G_2$:

$$k_t = 8\,G^*\,a, \qquad \frac{1}{G^*} = \frac{2-\nu_1}{G_1} + \frac{2-\nu_2}{G_2}$$

As the tangential force rises toward $\mu F$, an annulus at the patch edge starts slipping while the centre still sticks; full sliding begins at $F_t = \mu F_n$. The book reports that the Cattaneo–Mindlin approximation is accurate to about 1% for the overall force–displacement relation.

## Takeaways for the grain solver

- **Real contacts are non-linear** ($F \propto d^{3/2}$). PBD treats overlap as a hard constraint instead, which is equivalent to infinitely stiff grains. That is right for sand, but means grains cannot model squash (rubber, gummies) without a softer, Hertz-style compliance.
- **Tangential stiffness depends on load** through $a$: harder-pressed grains resist sliding more stiffly. The PBD friction rule, which scales the friction limit by overlap, captures the same trend.
- **Use $E^*$ and $R$** if a compliant contact (XPBD) is added later: they give physically meaningful stiffness from material properties.

## Cautions

- Hertz assumes small, frictionless, elastic contacts between smooth bodies. Real grains are rough and angular.
- The Mindlin factors are recalled; check them in the book's chapter on tangential loading.
