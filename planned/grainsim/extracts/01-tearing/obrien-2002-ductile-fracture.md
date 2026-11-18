# Graphical Modeling and Animation of Ductile Fracture

- **Authors:** James F. O'Brien, Adam W. Bargteil, Jessica K. Hodgins
- **Published:** ACM Transactions on Graphics 21(3), SIGGRAPH 2002, pp. 291–294
- **Links:** <https://cal.cs.umbc.edu/Papers/Obrien-2002-GMA> · <https://escholarship.org/uc/item/1pb4c21m>
- **Source used:** ⚠️ **Not read from the paper.** The PDF hosts refused automated downloads from this session (eScholarship blocks scripts; the Berkeley graphics site's certificate is invalid). This extract is written from knowledge of the paper and of the 1999 brittle-fracture paper it extends (O'Brien and Hodgins, SIGGRAPH 1999), checked against the abstract. **Verify every equation against the original before implementing.**

## Summary

The 2002 paper extends O'Brien and Hodgins' 1999 brittle-fracture method to ductile materials (metals, plastics, and by extension dough-like food). It adds a plastic strain to each tetrahedron, so material stretches and thins permanently before it tears. The abstract describes the change as simple and computationally inexpensive.

## Key equations (from the 1999 and 2002 papers, as recalled)

**Strain split.** Total strain $\varepsilon$ is split into elastic and plastic parts; only the elastic part produces stress:

$$\varepsilon_e = \varepsilon - \varepsilon_p$$

**Yield and plastic flow.** With $\varepsilon'$ the deviatoric (shape-changing) part of the elastic strain and $\alpha_Y$ the elastic limit, plastic strain grows only when $\lVert \varepsilon' \rVert$ exceeds the limit:

$$\Delta\varepsilon_p = \frac{\lVert\varepsilon'\rVert - \alpha_Y}{\lVert\varepsilon'\rVert}\,\varepsilon' \quad \text{if } \lVert\varepsilon'\rVert > \alpha_Y$$

**Plastic limit.** Total plastic strain is capped at $\alpha_2$; past it, the material can only respond elastically:

$$\varepsilon_p \leftarrow (\varepsilon_p + \Delta\varepsilon_p)\,\min\!\left(1,\; \frac{\alpha_2}{\lVert\varepsilon_p + \Delta\varepsilon_p\rVert}\right)$$

**Separation tensor (1999 fracture criterion).** At each node, the tensile forces $f^+$ and compressive forces $f^-$ from the surrounding elements are combined, with $m(a) = a a^{T}/\lVert a\rVert$ (and $m(0) = 0$):

$$\varsigma = \tfrac12\left( -m(f^+) + \sum_{i} m(f^+_i) + m(f^-) - \sum_{i} m(f^-_i) \right)$$

If the largest eigenvalue $v^+$ of $\varsigma$ exceeds the material toughness $\tau$, a crack is started through that node, perpendicular to the matching eigenvector, and the mesh is split along that plane.

## Takeaways for the grain solver

- **Stretch first, then tear.** Bread and meat stretch plastically before they tear. A particle tearing model needs the same two stages: bonds that lengthen permanently past a yield limit, and break past a larger one.
- **Two limits, two parameters.** "Yield" ($\alpha_Y$) and "plastic limit" ($\alpha_2$) are intuitive artist controls for how stretchy a material is before it tears.
- **Crack direction from the largest tension** (the top eigenvector) is the standard rule, also used by the later MPM papers.

## Cautions

- Mesh-splitting fracture needs remeshing and creates small, unstable elements; the later papers in this folder exist mainly to avoid that.
- Everything above is from recall, not from the PDF. The paper's notation (for example $\alpha_Y$ versus "elastic limit") may differ.
