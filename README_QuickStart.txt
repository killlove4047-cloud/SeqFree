SeqFree Windows Portable 3.1.0  |  Windows 10 / 11 x64
Code-free, HPC-free, Fee-free — Routine plant resequencing on your desktop
(Evolved from PhenoBSA v1.x)
中文操作步骤请打开同目录中的「使用说明.txt」。

For an English first launch, extract the entire archive and run Start_in_English.cmd.
Use EN or ZH in the upper right to switch. The last choice is saved with this copy.

1. Extract the entire archive to a new writable folder on a drive with ample free space
   (e.g., F:\SeqFree-3.1.0). Do not run the EXE from inside the ZIP.
2. Double-click SeqFree.exe. This Portable package includes runtime\python.exe.
   Keep the runtime, scripts, app and vendor directories together.
   For an in-place upgrade from PhenoBSA 1.3.x, exit the old app and its local service
   before launching SeqFree.exe.
3. The six-step guide highlights the home controls but does not lock the workbench.
   Click a highlighted option to use it; click another workbench control to close the
   guide and continue that same action. No job starts merely by finishing the guide.
4. On every launch, SeqFree checks the local WSL2 and bioinformatics environment.
   On a first Windows setup, missing WSL/tools trigger the automatic setup flow.
   Windows UAC approval, BIOS changes and any required restart still need your action.
   For FASTQ, select R1/R2 and the matching reference FASTA. VCF analysis does not need WSL2.
5. Keep automatic scheduling enabled. In Raw Data mode, fastp reports are preserved.
   Enable the cleaned FASTQ option if you also want the trimmed pairs on disk.

If the browser does not open, run Launch_SeqFree_Debug.bat and check runs\studio_launcher.log.

SeqFree 3.1.0

While a job is running, Monitor shows Restart beside Stop. Check CPU and disk
activity before confirming. This action restarts only the selected job with
its saved settings. It checks existing indexes, complete sample alignments,
variant blocks, VCFs and eligible later outputs. Incomplete alignments start
over for each affected sample. Percentages may drop while checking files.
Use History and Resume for interrupted or cancelled jobs. Keep all inputs,
the original runs directory and the working drive.

Optional WSL launch check: run WSL启动自检.cmd. It checks direct script input,
tool availability and paths from the most recent FASTQ job when available.
It writes a local log to runs\WSL_start_check.txt without launching alignment.

Use the actual number of individuals in each bulk. Both fields default to 20.
Check sample assignments and the reference assembly before starting. The file
picker uses local paths. Browser uploads and drag-and-drop copy files.

Progress is an estimate. After ten minutes without a new log entry, refresh the
status and check CPU and disk activity before restarting. Cancel closes the
cache prompt without removing files.

A 3/3 interval requires all three methods to support at least one common
window. HIGH and MODERATE counts cover all candidate rows. The overview
previews up to 2,000. Use the candidate tab for full searches and exports.

Keep interactive_viewer.html beside large offline reports.
For full feature details, see CHANGELOG_3.1.0.md and README.md.
