.. _ref_mapdl_api:

``Mapdl`` module
================

``Mapdl`` methods and attributes
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. currentmodule:: ansys.mapdl.core

.. autoclass:: ansys.mapdl.core.mapdl.MapdlBase

.. autosummary::
   :toctree: _autosummary

   Mapdl.add_file_handler
   Mapdl.allow_ignore
   Mapdl.busy
   Mapdl.chain_commands
   Mapdl.check_parameter_names
   Mapdl.cwd
   Mapdl.default_file_type_for_plots
   Mapdl.directory
   Mapdl.do
   Mapdl.dowhile
   Mapdl.exit
   Mapdl.exited
   Mapdl.exiting
   Mapdl.export_mesh
   Mapdl.file_type_for_plots
   Mapdl.finish_job_on_exit
   Mapdl.force_output
   Mapdl.get
   Mapdl.get_array
   Mapdl.get_etable
   Mapdl.get_esol
   Mapdl.get_etable
   Mapdl.get_nodal_constrains
   Mapdl.get_nodal_loads
   Mapdl.get_nsol
   Mapdl.get_value
   Mapdl.get_variable
   Mapdl.graphics_backend
   Mapdl.hostname
   Mapdl.ignore_errors
   Mapdl.info
   Mapdl.input_strings
   Mapdl.inquire
   Mapdl.is_alive
   Mapdl.is_console
   Mapdl.is_corba
   Mapdl.is_grpc
   Mapdl.jobid
   Mapdl.jobname
   Mapdl.kill_job
   Mapdl.last_response
   Mapdl.launched
   Mapdl.list_error_file
   Mapdl.list_files
   Mapdl.load_array
   Mapdl.load_mesh
   Mapdl.load_table
   Mapdl.locked
   Mapdl.logger
   Mapdl.mapdl_on_hpc
   Mapdl.mute
   Mapdl.muted
   Mapdl.name
   Mapdl.non_interactive
   Mapdl.on_docker
   Mapdl.open_apdl_log
   Mapdl.open_gui
   Mapdl.platform
   Mapdl.print_com
   Mapdl.process_is_alive
   Mapdl.progress
   Mapdl.remove_file_handler
   Mapdl.remove_temp_dir_on_exit
   Mapdl.result
   Mapdl.result_file
   Mapdl.run
   Mapdl.run_as_routine
   Mapdl.run_multiline
   Mapdl.save_selection
   Mapdl.scalar_param
   Mapdl.screenshot
   Mapdl.selector
   Mapdl.set_log_level
   Mapdl.thermal_result
   Mapdl.version


Constants
~~~~~~~~~
.. autosummary::
   :toctree: _autosummary

   plotting.ALLOWED_TARGETS
   plotting.BCS


``mapdl_grpc.MapdlGrpc`` methods
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

.. autoclass:: ansys.mapdl.core.mapdl_grpc.MapdlGrpc

.. autosummary::
   :toctree: _autosummary

   mapdl_grpc.MapdlGrpc.channel_state
   mapdl_grpc.MapdlGrpc.check_status
   mapdl_grpc.MapdlGrpc.connection
   mapdl_grpc.MapdlGrpc.download
   mapdl_grpc.MapdlGrpc.download_project
   mapdl_grpc.MapdlGrpc.download_result
   mapdl_grpc.MapdlGrpc.file
   mapdl_grpc.MapdlGrpc.ip
   mapdl_grpc.MapdlGrpc.is_local
   mapdl_grpc.MapdlGrpc.list_error_file
   mapdl_grpc.MapdlGrpc.list_files
   mapdl_grpc.MapdlGrpc.mute
   mapdl_grpc.MapdlGrpc.port
   mapdl_grpc.MapdlGrpc.upload


Session management and launcher
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

High-level helpers to start or connect to MAPDL instances live in the
:mod:`ansys.mapdl.core.launcher` module. Use :func:`ansys.mapdl.core.launcher.launch_mapdl`
to start or connect to an instance; for lower-level process control use
:func:`ansys.mapdl.core.launcher.launch_mapdl_process` or
:func:`ansys.mapdl.core.launcher.close_all_local_instances`. To stop an
instance, use :func:`ansys.mapdl.core.stop_mapdl`, exposed at the top level
of the package for consistency with
:func:`ansys.mapdl.core.launcher.launch_mapdl`.

.. autosummary::
   :toctree: _autosummary

   launcher.launch_mapdl
   launcher.launch_mapdl_process
   launcher.close_all_local_instances
   stop_mapdl


Transport-specific behavior
~~~~~~~~~~~~~~~~~~~~~~~~~~~

Note
    Some session-management and file-transfer behavior is transport-specific.
    For example, file upload/download and session persistence are implemented
    on the :class:`ansys.mapdl.core.mapdl_grpc.MapdlGrpc` subclass (see methods
    above). Local sessions may automatically make files available for download
    while remote sessions require explicit :meth:`mapdl_grpc.MapdlGrpc.download`.
