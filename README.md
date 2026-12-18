# Built-in Self (BIST) Test by Output Data Modification (ODM)

TBW

## For Sid: Setup stuffs

1. Place the targeted benchmark circuit inside the benchmarks folder
2. Fill in the config.json, the first two entries are required, The polynomials will be calculated and reflected to the wrapper 
3. Plan the fault injection site in `fault_plan.csv`. I will cover this later
4. Create a modelsim project with all of the stuffs in `/rtl`, `/tb`, and the targeted benchmark circuit. You should see errors if you compile the project, that is because the wrapper is not there, just ignore and do next step.
5. In modelsim terminal, run `do run_faults.do 50 auto`, the first argument should be the specified `cube_budget` in `config.json`, you can ignore the second argument

## About `cube_budget` in `config.json`:

Basically the original ODM thesis proposed that we can have circuit built from the truth table that behaves just like the original circuit, without actually having a copy of the original circuit (cube selection). If you want to see how that works please read section 6.2.2 of the paper. 

The higher the `cube_budget`, the higher the prediction accuracy, therefore higher fault coverage. But by increasing this we will have a bigger circuit size.

You can leave it as 50 if you are not testing a very circuit (c1908.v is tested and 50 is good, this have 880 gates in total, )

If you see the fault free run can't produce the same signatures (you are not seeing `PASS: both signatures match` in the terminal output), you need to increase the cube budget.

## About `test_length` in `config.json`:

Again that's another tradeoff. By increasing it you have better coverage in trade of testing time. You'll probably need to play with this.

## About `fault_plan.csv`

There are three columns:

The first column is just the name, if you want to have a trial with more than one fault, the name of the trial needs to be the same.

The second column is the fault injection site, which is just the net where you want to inject the fault at.

The third column is the fault type, it needs to be either 1 or 0.

## Interpreting the terminal output

In the fault plan I have these three trials with five faults:

```
#   1 single_sa0_fault  N917=SA0
#   2 double_sa0_fault  N1488=SA0, N1387=SA0
#   3 double_sa1_fault  N1235=SA1, N190=SA1
```

If you run this as is you should be able to see stuffs below at the end of the terminal output:
```
# Trial 1/3  MISR=06c2291 COUNT=2015 misr_pass=0 odm_pass=0 changed=17
# Trial 2/3  MISR=15e6ba9 COUNT=2087 misr_pass=0 odm_pass=0 changed=2305
# Trial 3/3  MISR=183c088 COUNT=2072 misr_pass=0 odm_pass=0 changed=2162
```

Both the MISR and the ODM detects the faults in all of the trials which is good.

## General idea of the ODM

Suppose the fault-free MISR produces the quotient sequence below, and the cube selection algorithm generates an imperfect modifier.

```
q (fault-free) = 10110010
s (modifier)   = 10100011
-------------------------
q XOR s        = 00010001
```

There are two ones, so we know that a fault-free circuit produces two ones. This is the `GOLD_COUNT` in the top module.

Now suppose we inject a fault:

```
q (faulty)     = 11110010
s (modifier)   = 10100011
-------------------------
q XOR s        = 01010001
```

Now we have three ones, that means we now have a fault since the count doesn't match up with the fault-free count. BTW Having a lower cube budget doesn't necessarily means that we can't detect the fault, since we are comparing q XOR s, but it does make possibility of having faults unchecked higher.

Notice that we know that there is a fault but we don't know where it is, this is not our job LMAO
