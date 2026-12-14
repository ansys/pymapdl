.. _ref_cms_user_guide:

======================================
Component mode synthesis superelements
======================================

Component mode synthesis (CMS) replaces part of a model with a superelement:
a small matrix built from the interface degrees of freedom and a few
fixed-interface modes of that part. You generate the superelement once and
reuse it in several assemblies, so each assembly solves only the unreduced
parts plus the superelements. You can then expand the reduced solution back
to the full mesh of any component to read its displacements and stresses.

The :mod:`ansys.mapdl.core.cms` module runs the three MAPDL passes for you.


Run the three passes
====================

#. :func:`generate_component() <ansys.mapdl.core.cms.generate_component>`
   reduces the selected elements to a superelement and copies its files to a
   client directory.
#. :func:`solve_modal() <ansys.mapdl.core.cms.solve_modal>` adds
   superelements to the model in the session and solves the modal analysis
   of the assembly.
#. :func:`expand_component() <ansys.mapdl.core.cms.expand_component>`
   expands the modal solution to the full mesh of one component.

This example reduces the free half of a cantilever bar, then solves the
assembly made of the other half and the superelement:

.. code:: python

    from ansys.mapdl.core import cms

    # Model of the whole bar is in the session, fixed at x=0.
    mapdl.esel("S", "CENT", "X", 0.5, 1.0)
    mapdl.nsel("S", "LOC", "X", 0.5)
    mapdl.cm("IFACE", "NODE")
    part = cms.generate_component(mapdl, "partb", "IFACE", 20, "cms_files")

    mapdl.esel("S", "CENT", "X", 0, 0.5)
    solution = cms.solve_modal(mapdl, [part], 6)
    print(solution.frequencies)

    cms.expand_component(mapdl, solution, part)
    stress = mapdl.post_processing.nodal_eqv_stress()

The interface is a node component. Model nodes connect to the superelement
when they have the same number and location as its master nodes, or when they
only share the location. In the second case, the
:func:`solve_modal() <ansys.mapdl.core.cms.solve_modal>` function couples
them with the ``CPINTF`` command. A model node that has a master node number
but another location raises an error, because the ``SE`` command would
silently move it.


Generate components in parallel
===============================

Each generation pass is independent, so you can run them on a
:class:`MapdlPool <ansys.mapdl.core.pool.MapdlPool>` instance. The
``build()`` function is yours: it builds the component model, selects its
elements, and defines the ``IFACE`` node component. Because the pool returns
results in completion order, index them by name:

.. code:: python

    def reduce(mapdl, name):
        build(mapdl, name)
        return cms.generate_component(mapdl, name, "IFACE", 20, f"cms_files/{name}")


    parts = {p.name: p for p in pool.map(reduce, ["parta", "partb"])}

The returned components hold client-side files. The
:func:`solve_modal() <ansys.mapdl.core.cms.solve_modal>` and
:func:`expand_component() <ansys.mapdl.core.cms.expand_component>`
functions upload them, replacing any file of the same name in the MAPDL
working directory, so a component always uses its own files. For the same
reason, the client directory must not be the MAPDL working directory of a
local session. The local workflow is tested against MAPDL. The remote upload
path is covered by unit tests only.


Solve several assemblies
========================

Each call to :func:`solve_modal() <ansys.mapdl.core.cms.solve_modal>` adds
the superelements to the model and leaves them there. Calling it again on
the same model raises an error. To solve another assembly, rebuild its
unreduced parts in a new model, for example after the ``/CLEAR`` command.
Number its nodes away from the master nodes with the ``NUMSTR`` command.
The ``build_part_a()`` function is yours:

.. code:: python

    for length in (0.3, 0.7):
        mapdl.clear()
        mapdl.prep7()
        mapdl.numstr("NODE", 10000)
        build_part_a(mapdl, length)
        solution = cms.solve_modal(mapdl, [part], 6, jobname=f"use{length}")


Limitations
===========

* Only the fixed-interface method (``CMSOPT,FIX``) is used.
* Only modal analysis is supported in the use pass.
* Superelements are linear. Define the density, because the generation pass
  needs the mass.
* MAPDL requires the generation pass to have no constraints, so
  :func:`generate_component() <ansys.mapdl.core.cms.generate_component>`
  deletes the constraints on the nodes of the reduced part, even if the
  generation fails. Apply constraints in the use pass.
* The substructure analysis settings and the master DOFs stay in the
  database after the generation pass, even if it fails. Set the analysis
  type with the ``ANTYPE`` command before the next solve.
* Each pass needs its own files:

  - Use pass: ``<name>.sub``.
  - Expansion pass: ``<name>.db``, ``.sub``, ``.cms``, ``.seld``, ``.esav``,
    ``.full``, and ``.LN22`` from the generation pass, plus
    ``<jobname>.dsub`` from the use pass. When both the generation and the
    expansion are distributed, the expansion also needs the per-process
    ``<name>N.esav`` and ``<name>N.seld`` files.

  :func:`generate_component() <ansys.mapdl.core.cms.generate_component>`
  copies exactly these files, and
  :func:`expand_component() <ansys.mapdl.core.cms.expand_component>` checks
  that all of them still exist before MAPDL runs.

* The expansion replaces the model in the session with the generation model
  of the component, and writes ``<name>.rst``. Expanding the same component
  again overwrites this file.
