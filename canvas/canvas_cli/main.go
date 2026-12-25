// Prints every canvas-cli command, one per line, with its aliases and flags:
//
//	quizzes submissions [sub]: --help
//
// It reads the program's own command tree, runs no command and contacts no
// Canvas server. canvas/README.md, "canvas-cli commands", says how it is used.
package main

import (
	"fmt"
	"sort"
	"strings"

	"github.com/jjuanrivvera/canvas-cli/commands"
	"github.com/spf13/cobra"
	"github.com/spf13/pflag"
)

func main() {
	root := commands.GetRootCmd()
	var lines []string
	var walk func(c *cobra.Command)
	walk = func(c *cobra.Command) {
		line := strings.TrimSpace(strings.TrimPrefix(c.CommandPath(), root.Name()))
		if line == "" {
			line = "(every command)"
		}
		if len(c.Aliases) > 0 {
			line += " [" + strings.Join(c.Aliases, " ") + "]"
		}
		line += ":"
		c.LocalFlags().VisitAll(func(f *pflag.Flag) { line += " --" + f.Name })
		lines = append(lines, line)
		for _, s := range c.Commands() {
			walk(s)
		}
	}
	walk(root)
	sort.Strings(lines)
	for _, line := range lines {
		fmt.Println(line)
	}
}
