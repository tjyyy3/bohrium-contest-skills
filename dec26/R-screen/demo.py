"""A real, offline example. Write into a new directory chosen by the caller."""
import argparse
from pathlib import Path
from review import BASE,build,freeze,read,verify


def demo(target):
    target.mkdir(parents=True,exist_ok=False)
    ex=BASE/"example"
    run=target/"work"
    result=target/"result.json"
    freeze(argparse.Namespace(input=ex/"input",plan=ex/"plan.json",work=run,
                              map=None,amend=None,reason=None))
    build(argparse.Namespace(work=run,notes=ex/"notes.json",answer=ex/"answer.json",out=result,reason=None))
    verify(argparse.Namespace(work=run,result=result,external=False))
    obj=read(result)
    print("\nSYNTHETIC EXAMPLE\n"+obj["verdict"])
    print("Strongest challenge:",obj["strongest_challenge"]["basis"]["evidence"])
    print("Next check:",obj["next_check"]["design"])
    print("Inspect",run/"readout.md","and",result)
    return run


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target",type=Path,help="new output directory")
    args=parser.parse_args()
    try:
        demo(args.target)
    except FileExistsError:
        parser.error("Choose a fresh output directory.")
