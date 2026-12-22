use clap::Subcommand;

#[derive(Subcommand)]
enum Command {
    Run,
}

pub struct Cli {
    command: Command,
}
