#!/bin/bash

for rps in 200 400 800 1600
do
  echo "Running with RPS=$rps"
  ./executor -env=baremetal -rounds=1 -rps=$rps -intensity=50000
done
