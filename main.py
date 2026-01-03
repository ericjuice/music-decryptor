import argparse
import logging
from core import MusicDecryptor

def run_decrypt(input_dir, output_dir):
    decryptor = MusicDecryptor()
    decryptor.decrypt_dir(input_dir, output_dir)

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
    parser = argparse.ArgumentParser()
    parser.add_argument("-i", "--input", type=str, required=True, help="Please input input directory")
    parser.add_argument("-o", "--output", type=str, required=True, help="Please input output directory")
    args = parser.parse_args()
    run_decrypt(args.input, args.output)
