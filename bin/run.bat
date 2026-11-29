@echo off
chcp 65001 >nul
python "%~dp0s7_signal_sim.py" %*
